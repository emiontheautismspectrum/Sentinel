// Package integration runs the API against a real PostgreSQL/PostGIS and Redis.
//
// Skipped unless TEST_DATABASE_URL (and TEST_REDIS_ADDR) are set; scripts/test-integration.sh
// starts both with docker compose and runs this package. Every run uses its own schema and
// drops it at the end, so a shared database is not touched.
package integration

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/redis/go-redis/v9"

	"uzspace/backend/internal/config"
	apihttp "uzspace/backend/internal/http"
	"uzspace/backend/internal/queue"
	"uzspace/backend/internal/store"
	"uzspace/backend/migrations"
)

type env struct {
	t     *testing.T
	srv   *httptest.Server
	st    *store.Store
	raw   *pgxpool.Pool
	rdb   *redis.Client
	cfg   config.Config
	token string
}

func setup(t *testing.T, mutate func(*config.Config)) *env {
	t.Helper()
	dbURL, redisAddr := os.Getenv("TEST_DATABASE_URL"), os.Getenv("TEST_REDIS_ADDR")
	if dbURL == "" || redisAddr == "" {
		t.Skip("TEST_DATABASE_URL / TEST_REDIS_ADDR not set")
	}
	ctx := context.Background()
	schema := "it_" + strings.ReplaceAll(uuid.NewString()[:8], "-", "")
	admin, err := pgxpool.New(ctx, dbURL)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := admin.Exec(ctx, `CREATE EXTENSION IF NOT EXISTS postgis`); err != nil {
		t.Fatal(err)
	}
	if _, err := admin.Exec(ctx, `CREATE SCHEMA `+schema); err != nil {
		t.Fatal(err)
	}
	u, _ := url.Parse(dbURL)
	q := u.Query()
	q.Set("search_path", schema+",public")
	u.RawQuery = q.Encode()

	st, err := store.New(ctx, u.String())
	if err != nil {
		t.Fatal(err)
	}
	if err := st.Migrate(ctx, migrations.FS); err != nil {
		t.Fatal(err)
	}
	raw, err := pgxpool.New(ctx, u.String())
	if err != nil {
		t.Fatal(err)
	}
	cfg := config.Config{MaxAreaKm2: 100, ModelVersion: "rf_v1", ResultsDir: t.TempDir(), HealthTimeout: time.Second}
	if mutate != nil {
		mutate(&cfg)
	}
	qu := queue.New(redisAddr)
	rdb := redis.NewClient(&redis.Options{Addr: redisAddr})
	srv := httptest.NewServer(apihttp.New(cfg, st, qu).Handler())
	t.Cleanup(func() {
		srv.Close()
		raw.Close()
		st.Close()
		_ = qu.Close()
		_ = rdb.Close()
		_, _ = admin.Exec(ctx, `DROP SCHEMA `+schema+` CASCADE`)
		admin.Close()
	})
	return &env{t: t, srv: srv, st: st, raw: raw, rdb: rdb, cfg: cfg, token: cfg.APIToken}
}

func (e *env) do(method, path string, body any) (int, http.Header, []byte) {
	e.t.Helper()
	var rd *bytes.Reader
	if body != nil {
		b, _ := json.Marshal(body)
		rd = bytes.NewReader(b)
	} else {
		rd = bytes.NewReader(nil)
	}
	req, _ := http.NewRequest(method, e.srv.URL+path, rd)
	req.Header.Set("Content-Type", "application/json")
	if e.token != "" {
		req.Header.Set("Authorization", "Bearer "+e.token)
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		e.t.Fatal(err)
	}
	defer resp.Body.Close()
	var buf bytes.Buffer
	_, _ = buf.ReadFrom(resp.Body)
	return resp.StatusCode, resp.Header, buf.Bytes()
}

func (e *env) json(method, path string, body any, wantCode int) map[string]any {
	e.t.Helper()
	code, _, b := e.do(method, path, body)
	if code != wantCode {
		e.t.Fatalf("%s %s: status %d want %d: %s", method, path, code, wantCode, b)
	}
	var m map[string]any
	_ = json.Unmarshal(b, &m)
	return m
}

func (e *env) exec(sql string, args ...any) {
	e.t.Helper()
	if _, err := e.raw.Exec(context.Background(), sql, args...); err != nil {
		e.t.Fatalf("%s: %v", sql, err)
	}
}

const square = `{"type":"Polygon","coordinates":[[[71.0,40.9],[71.05,40.9],[71.05,40.95],[71.0,40.95],[71.0,40.9]]]}`

func (e *env) newAOI(name string) string {
	e.t.Helper()
	m := e.json("POST", "/api/aois", map[string]any{"name": name, "geometry": json.RawMessage(square)}, 201)
	return m["id"].(string)
}

var periods = map[string]any{"period_before": "2024-06-01/2024-08-31", "period_after": "2025-06-01/2025-08-31"}

func analysisReq(aoi string) map[string]any {
	m := map[string]any{"aoi_id": aoi}
	for k, v := range periods {
		m[k] = v
	}
	return m
}

// finish plays the worker: marks the job done and stores a result with one polygon.
func (e *env) finish(job, model string, lossHa float64) {
	e.t.Helper()
	e.exec(`UPDATE analysis_job SET status='done', started_at=now(), finished_at=now(), model_version=$2 WHERE id=$1`, job, model)
	e.exec(`INSERT INTO analysis_result (job_id, forest_area_ha, loss_area_ha, loss_percent, layers) VALUES ($1, 100, $2, 1, '{"before_rgb":"/layers/x.png"}')`, job, lossHa)
	e.exec(`INSERT INTO loss_polygon (job_id, geom, area_ha, cause, cause_confidence, cause_evidence)
	        VALUES ($1, ST_GeomFromText('POLYGON((71.01 40.91,71.02 40.91,71.02 40.92,71.01 40.92,71.01 40.91))', 4326), $2, 'logging', 'medium', 'test')`, job, lossHa)
}

func TestAOILifecycleAndPagination(t *testing.T) {
	e := setup(t, nil)
	a := e.newAOI("first")
	b := e.newAOI("second")
	if got := e.json("GET", "/api/aois/"+a, nil, 200); got["name"] != "first" {
		t.Fatalf("get: %v", got)
	}
	if got := e.json("PATCH", "/api/aois/"+a, map[string]any{"name": " renamed "}, 200); got["name"] != "renamed" {
		t.Fatalf("rename: %v", got)
	}
	code, hdr, body := e.do("GET", "/api/aois?limit=1", nil)
	var list []map[string]any
	_ = json.Unmarshal(body, &list)
	if code != 200 || len(list) != 1 || hdr.Get("X-Total-Count") != "2" {
		t.Fatalf("page: %d %d total=%s", code, len(list), hdr.Get("X-Total-Count"))
	}
	if list[0]["id"] != b { // newest first
		t.Fatalf("order: %v", list[0]["id"])
	}
	e.json("POST", "/api/aois", map[string]any{"name": "bad", "geometry": json.RawMessage(`{"type":"Point","coordinates":[1,1]}`)}, 400)
	e.json("DELETE", "/api/aois/"+a, nil, 204)
	e.json("GET", "/api/aois/"+a, nil, 404)
}

func TestAnalysisQueueCacheAndModelVersion(t *testing.T) {
	e := setup(t, nil)
	ctx := context.Background()
	aoi := e.newAOI("area")
	before, _ := e.rdb.LLen(ctx, queue.AnalysisList).Result()

	m := e.json("POST", "/api/analyses", analysisReq(aoi), 202)
	job := m["job_id"].(string)
	after, _ := e.rdb.LLen(ctx, queue.AnalysisList).Result()
	if after != before+1 {
		t.Fatalf("queue length %d -> %d", before, after)
	}
	_ = e.rdb.LPop(ctx, queue.AnalysisList) // leave Redis as we found it
	if st := e.json("GET", "/api/analyses/"+job, nil, 200); st["status"] != "queued" {
		t.Fatalf("status: %v", st)
	}
	e.json("GET", "/api/analyses/"+job+"/result", nil, 409)

	e.finish(job, "rf_v1", 3.5)
	res := e.json("GET", "/api/analyses/"+job+"/result", nil, 200)
	if res["stats"].(map[string]any)["loss_area_ha"].(float64) != 3.5 {
		t.Fatalf("stats: %v", res["stats"])
	}
	feat := res["polygons"].(map[string]any)["features"].([]any)[0].(map[string]any)["properties"].(map[string]any)
	if feat["cause"] != "logging" || feat["cause_confidence"] != "medium" {
		t.Fatalf("polygon properties: %v", feat)
	}
	// second request is served from the finished job (200), no new job queued
	hit := e.json("POST", "/api/analyses", analysisReq(aoi), 200)
	if hit["job_id"] != job {
		t.Fatalf("cache hit returned another job: %v", hit["job_id"])
	}
	if n, _ := e.rdb.LLen(ctx, queue.AnalysisList).Result(); n != before {
		t.Fatalf("cache hit must not enqueue (len %d)", n)
	}
	// a result computed by another model is not a cache hit
	e.exec(`UPDATE analysis_job SET model_version='threshold_v1' WHERE id=$1`, job)
	e.json("POST", "/api/analyses", analysisReq(aoi), 202)
	_ = e.rdb.LPop(ctx, queue.AnalysisList)

	// history and latest
	code, hdr, _ := e.do("GET", "/api/analyses?aoi_id="+aoi+"&status=done", nil)
	if code != 200 || hdr.Get("X-Total-Count") != "1" {
		t.Fatalf("history: %d total=%s", code, hdr.Get("X-Total-Count"))
	}
	e.exec(`UPDATE analysis_job SET model_version='rf_v1' WHERE id=$1`, job)
	if l := e.json("GET", "/api/aois/"+aoi+"/analyses/latest", nil, 200); l["job_id"] != job {
		t.Fatalf("latest: %v", l["job_id"])
	}
	other := e.newAOI("empty")
	if m := e.json("GET", "/api/aois/"+other+"/analyses/latest", nil, 404); m["error"].(map[string]any)["code"] != "no_analysis" {
		t.Fatalf("latest of empty: %v", m)
	}
}

func TestCancelAndDeleteBusyAOI(t *testing.T) {
	e := setup(t, nil)
	ctx := context.Background()
	aoi := e.newAOI("area")
	job := e.json("POST", "/api/analyses", analysisReq(aoi), 202)["job_id"].(string)
	_ = e.rdb.LPop(ctx, queue.AnalysisList)

	if m := e.json("DELETE", "/api/aois/"+aoi, nil, 409); m["error"].(map[string]any)["code"] != "aoi_busy" {
		t.Fatalf("busy: %v", m)
	}
	if c := e.json("POST", "/api/analyses/"+job+"/cancel", nil, 202); c["status"] != "cancelled" {
		t.Fatalf("queued cancel: %v", c)
	}
	if st := e.json("GET", "/api/analyses/"+job, nil, 200); st["status"] != "cancelled" {
		t.Fatalf("status after cancel: %v", st)
	}
	e.json("POST", "/api/analyses/"+job+"/cancel", nil, 409) // already finished

	// running job: flag only, the worker stops at its next step
	job2 := e.json("POST", "/api/analyses", analysisReq(aoi), 202)["job_id"].(string)
	_ = e.rdb.LPop(ctx, queue.AnalysisList)
	e.exec(`UPDATE analysis_job SET status='running', started_at=now() WHERE id=$1`, job2)
	if c := e.json("POST", "/api/analyses/"+job2+"/cancel", nil, 202); c["status"] != "running" || c["cancel_requested"] != true {
		t.Fatalf("running cancel: %v", c)
	}
	var flag bool
	if err := e.raw.QueryRow(ctx, `SELECT cancel_requested FROM analysis_job WHERE id=$1`, job2).Scan(&flag); err != nil || !flag {
		t.Fatalf("cancel_requested not stored: %v %v", flag, err)
	}
	e.json("POST", "/api/analyses/"+uuid.NewString()+"/cancel", nil, 404)
	e.exec(`UPDATE analysis_job SET status='failed' WHERE id=$1`, job2)
	e.json("DELETE", "/api/aois/"+aoi, nil, 204) // now free; cascades to jobs
}

func TestMonitorsSchedulerAlerts(t *testing.T) {
	e := setup(t, nil)
	ctx := context.Background()
	aoi := e.newAOI("area")
	mon := e.json("POST", "/api/monitors", map[string]any{"aoi_id": aoi, "interval_days": 7, "alert_threshold_ha": 1.0}, 201)["id"].(string)

	ids, err := e.st.ScheduleDue(ctx, func(int) (store.Period, store.Period) {
		return store.Period{From: day("2024-06-01"), To: day("2024-06-30")}, store.Period{From: day("2025-06-01"), To: day("2025-06-30")}
	})
	if err != nil || len(ids) != 1 {
		t.Fatalf("schedule: %v %v", ids, err)
	}
	again, _ := e.st.ScheduleDue(ctx, func(int) (store.Period, store.Period) { return store.Period{}, store.Period{} })
	if len(again) != 0 {
		t.Fatalf("monitor scheduled twice: %v", again)
	}

	// a stuck running job is failed by the watchdog
	e.exec(`UPDATE analysis_job SET status='running', started_at = now() - interval '2 hours' WHERE id=$1`, ids[0])
	if n, err := e.st.FailStuckJobs(ctx, 40*time.Minute); err != nil || n != 1 {
		t.Fatalf("watchdog: %d %v", n, err)
	}
	if st := e.json("GET", "/api/analyses/"+ids[0].String(), nil, 200); st["error"] != "timeout" {
		t.Fatalf("stuck job: %v", st)
	}

	// finished monitor job above the threshold -> exactly one alert
	e.exec(`UPDATE analysis_job SET status='queued', error=NULL, finished_at=NULL WHERE id=$1`, ids[0])
	e.finish(ids[0].String(), "rf_v1", 2.5)
	for i := 0; i < 2; i++ {
		if _, err := e.st.CreateAlerts(ctx); err != nil {
			t.Fatal(err)
		}
	}
	code, hdr, body := e.do("GET", "/api/alerts?is_read=false", nil)
	var alerts []map[string]any
	_ = json.Unmarshal(body, &alerts)
	if code != 200 || len(alerts) != 1 || hdr.Get("X-Total-Count") != "1" {
		t.Fatalf("alerts: %d %s", code, body)
	}
	if m := e.json("POST", "/api/alerts/read-all", nil, 200); m["updated"].(float64) != 1 {
		t.Fatalf("read-all: %v", m)
	}
	if _, _, b := e.do("GET", "/api/alerts?is_read=false", nil); strings.TrimSpace(string(b)) != "[]" {
		t.Fatalf("unread after read-all: %s", b)
	}

	// PATCH / GET / DELETE of the monitor
	p := e.json("PATCH", "/api/monitors/"+mon, map[string]any{"active": false, "interval_days": 14}, 200)
	if p["active"] != false || p["interval_days"].(float64) != 14 {
		t.Fatalf("patch: %v", p)
	}
	if g := e.json("GET", "/api/monitors/"+mon, nil, 200); g["last_job"] == nil {
		t.Fatalf("last_job missing: %v", g)
	}
	e.json("PATCH", "/api/monitors/"+mon, map[string]any{}, 400)
	e.json("DELETE", "/api/monitors/"+mon, nil, 204)
	e.json("GET", "/api/monitors/"+mon, nil, 404)
	// the analysis the monitor started is kept, the alert is gone with the monitor
	e.json("GET", "/api/analyses/"+ids[0].String()+"/result", nil, 200)
	if n := count(t, e, `SELECT count(*) FROM alert`); n != 0 {
		t.Fatalf("alerts left after monitor delete: %d", n)
	}
}

func TestDistrictsImportAndEndpoints(t *testing.T) {
	e := setup(t, nil)
	ctx := context.Background()
	root := filepath.Join(t.TempDir(), "challenge4")
	good := filepath.Join(root, "zaamin")
	bad := filepath.Join(root, "broken")
	for _, d := range []string{good, bad} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	example, err := os.ReadFile("../../../docs/examples/result_v1.1_challenge4.json")
	if err != nil {
		t.Fatal(err)
	}
	_ = os.WriteFile(filepath.Join(good, "result.json"), example, 0o644)
	loss := `{"type":"FeatureCollection","features":[
	 {"type":"Feature","geometry":{"type":"Polygon","coordinates":[[[71.0,40.9],[71.01,40.9],[71.01,40.91],[71.0,40.91],[71.0,40.9]]]},
	  "properties":{"year":2021,"area_ha":6.5,"presumed_cause":"logging","cause_confidence":"high","construction_signal":true}},
	 {"type":"Feature","geometry":{"type":"Polygon","coordinates":[[[72.0,41.0],[72.01,41.0],[72.01,41.01],[72.0,41.01],[72.0,41.0]]]},
	  "properties":{"year":null,"area_ha":1.2,"presumed_cause":"fire","cause_confidence":"medium","construction_signal":false}}]}`
	_ = os.WriteFile(filepath.Join(good, "loss_zaamin.geojson"), []byte(loss), 0o644)
	_ = os.WriteFile(filepath.Join(bad, "result.json"), []byte(`{"schema_version":"1.0"}`), 0o644)

	n, err := e.st.ImportDistricts(ctx, root)
	if err != nil || n != 1 {
		t.Fatalf("import: %d %v (the broken folder must be skipped, not fatal)", n, err)
	}
	code, _, body := e.do("GET", "/api/districts", nil)
	if code != 200 || !strings.Contains(string(body), `"zaamin"`) {
		t.Fatalf("list: %d %s", code, body)
	}
	doc := e.json("GET", "/api/districts/zaamin/result", nil, 200)
	if doc["schema_version"] != "1.1" || len(doc["periods"].([]any)) == 0 {
		t.Fatalf("result: %v", doc["schema_version"])
	}
	// loss polygons live in PostGIS and can be filtered
	count := func(q string) (int, string) {
		code, hdr, b := e.do("GET", "/api/districts/zaamin/loss"+q, nil)
		if code != 200 {
			t.Fatalf("loss%s: %d %s", q, code, b)
		}
		var fc struct{ Features []map[string]any }
		_ = json.Unmarshal(b, &fc)
		return len(fc.Features), hdr.Get("X-Total-Count")
	}
	if n, tot := count(""); n != 2 || tot != "2" {
		t.Fatalf("all loss: %d %s", n, tot)
	}
	if n, _ := count("?year=2021"); n != 1 {
		t.Fatalf("year filter: %d", n)
	}
	if n, _ := count("?cause=fire"); n != 1 {
		t.Fatalf("cause filter: %d", n)
	}
	if n, _ := count("?min_area_ha=5"); n != 1 {
		t.Fatalf("size filter: %d", n)
	}
	if n, _ := count("?bbox=70.9,40.8,71.1,41.0"); n != 1 {
		t.Fatalf("bbox filter: %d", n)
	}
	if n, _ := count("?limit=1"); n != 1 {
		t.Fatalf("limit: %d", n)
	}
	e.json("GET", "/api/districts/zaamin/loss?cause=x", nil, 400)
	e.json("GET", "/api/districts/zaamin/loss?bbox=1,2", nil, 400)
	e.json("GET", "/api/districts/nope/loss", nil, 404)
	if _, _, b := e.do("GET", "/api/districts/zaamin/loss?year=2021", nil); !strings.Contains(string(b), `"construction_signal": true`) {
		t.Fatalf("construction_signal not passed through: %s", b)
	}
	e.json("GET", "/api/districts/nope/result", nil, 404)
	e.json("GET", "/api/districts/..%2Fetc/result", nil, 404)
	// importing again updates instead of failing
	if n, err := e.st.ImportDistricts(ctx, root); err != nil || n != 1 {
		t.Fatalf("re-import: %d %v", n, err)
	}
	// removing a district folder removes it from the API
	_ = os.RemoveAll(good)
	if n, err := e.st.ImportDistricts(ctx, root); err != nil || n != 0 {
		t.Fatalf("after removal: %d %v", n, err)
	}
	e.rdb.Del(ctx, "districts:list", "districts:result:zaamin") // what main() does via PurgeCache after the import
	e.json("GET", "/api/districts/zaamin/result", nil, 404)
	// a missing folder is not an error (no district results provided)
	if n, err := e.st.ImportDistricts(ctx, filepath.Join(root, "missing")); err != nil || n != 0 {
		t.Fatalf("missing root: %d %v", n, err)
	}
}

func TestNDVITerritoryDatesPairsAndTasks(t *testing.T) {
	e := setup(t, nil)
	ctx := context.Background()
	aoi := e.newAOI("area")
	for _, row := range []struct {
		d     string
		cloud float64
	}{{"2023-06-05", 2}, {"2023-07-15", 10}, {"2024-06-08", 4}, {"2024-06-18", 90}} {
		e.exec(`INSERT INTO scene (aoi_id, date, cloud_pct, ndvi_mean, preview, ndvi_map, bounds)
		        VALUES ($1, $2, $3, 0.5, '/p.png', '/n.png', '[[40.9,71.0],[40.95,71.05]]')`, aoi, row.d, row.cloud)
	}
	terr := e.json("GET", "/api/territory?aoi_id="+aoi, nil, 200)
	if terr["scenes"].(map[string]any)["count"].(float64) != 4 || len(terr["bbox"].([]any)) != 4 || terr["source"] == nil {
		t.Fatalf("territory: %v", terr)
	}
	dates := e.json("GET", "/api/dates?aoi_id="+aoi, nil, 200)
	if rec := dates["recommended"].(map[string]any); rec["before"] != "2023-06-05" || rec["after"] != "2024-06-08" {
		t.Fatalf("recommended: %v", rec)
	}
	// a cloudy date or a date without a scene is not a valid pair
	bad := e.json("GET", "/api/aois/"+aoi+"/ndvi-analysis?from=2023-06-05&to=2024-06-18", nil, 422)
	errObj := bad["error"].(map[string]any)
	if errObj["code"] != "PAIR_UNAVAILABLE" || len(errObj["available_pairs"].([]any)) == 0 {
		t.Fatalf("pair error: %v", bad)
	}
	e.json("GET", "/api/aois/"+aoi+"/ndvi-analysis?from=2023-07-15&to=2023-06-05", nil, 400)
	e.json("GET", "/api/aois/"+uuid.NewString()+"/ndvi-analysis?from=2023-06-05&to=2024-06-08", nil, 404)

	// a valid pair creates one queued task; asking again returns the same task, not a second one
	before, _ := e.rdb.LLen(ctx, queue.AnalysisList).Result()
	first := e.json("GET", "/api/aois/"+aoi+"/ndvi-analysis?from=2023-06-05&to=2024-06-08", nil, 202)
	second := e.json("GET", "/api/aois/"+aoi+"/ndvi-analysis?from=2023-06-05&to=2024-06-08", nil, 202)
	if first["task_id"] != second["task_id"] {
		t.Fatalf("duplicate tasks: %v %v", first["task_id"], second["task_id"])
	}
	if after, _ := e.rdb.LLen(ctx, queue.AnalysisList).Result(); after != before+1 {
		t.Fatalf("queue %d -> %d", before, after)
	}
	_ = e.rdb.LPop(ctx, queue.AnalysisList)

	// the worker finishes it: result is served with source and ids
	task := first["task_id"].(string)
	e.exec(`UPDATE ndvi_task SET status='done', finished_at=now(), result='{"kind":"analysis","zones":{"type":"FeatureCollection","features":[]}}' WHERE id=$1`, task)
	done := e.json("GET", "/api/aois/"+aoi+"/ndvi-analysis?from=2023-06-05&to=2024-06-08", nil, 200)
	if done["status"] != "done" || done["source"] == nil || done["zones"] == nil {
		t.Fatalf("done: %v", done)
	}
	if poll := e.json("GET", "/api/ndvi-tasks/"+task, nil, 200); poll["status"] != "done" {
		t.Fatalf("poll: %v", poll)
	}
	// plots need at least 3 dates; a failed task is reported, not retried within a minute
	e.json("GET", "/api/plots?aoi_id="+aoi, nil, 202)
	_ = e.rdb.LPop(ctx, queue.AnalysisList)
	e.exec(`UPDATE ndvi_task SET status='failed', error='boom', finished_at=now() WHERE kind='plots'`)
	if f := e.json("GET", "/api/plots?aoi_id="+aoi, nil, 200); f["status"] != "failed" || f["error"] != "boom" {
		t.Fatalf("failed plots: %v", f)
	}
	empty := e.newAOI("no scenes")
	e.json("GET", "/api/plots?aoi_id="+empty, nil, 409)
}

func TestBearerToken(t *testing.T) {
	e := setup(t, func(c *config.Config) { c.APIToken = "s3cret" })
	e.token = ""
	if code, _, _ := e.do("GET", "/api/aois", nil); code != 401 {
		t.Fatalf("no token: %d", code)
	}
	if code, _, _ := e.do("GET", "/api/health", nil); code != 200 && code != 503 {
		t.Fatalf("health must stay open: %d", code)
	}
	e.token = "s3cret"
	if code, _, _ := e.do("GET", "/api/aois", nil); code != 200 {
		t.Fatalf("with token: %d", code)
	}
}

func TestResultIsServedFromRedisCache(t *testing.T) {
	e := setup(t, nil)
	ctx := context.Background()
	aoi := e.newAOI("area")
	job := e.json("POST", "/api/analyses", analysisReq(aoi), 202)["job_id"].(string)
	_ = e.rdb.LPop(ctx, queue.AnalysisList)
	e.finish(job, "rf_v1", 1.0)
	e.json("GET", "/api/analyses/"+job+"/result", nil, 200)
	if n, _ := e.rdb.Exists(ctx, "result:"+job).Result(); n != 1 {
		t.Fatal("result was not cached in Redis")
	}
	// the cached body wins over the database: proves the second call does not hit PostgreSQL for the body
	e.exec(`UPDATE analysis_result SET loss_area_ha = 99 WHERE job_id=$1`, job)
	res := e.json("GET", "/api/analyses/"+job+"/result", nil, 200)
	if res["stats"].(map[string]any)["loss_area_ha"].(float64) != 1.0 {
		t.Fatalf("expected the cached body, got %v", res["stats"])
	}
	_ = e.rdb.Del(ctx, "result:"+job)
}

func count(t *testing.T, e *env, sql string) int {
	t.Helper()
	var n int
	if err := e.raw.QueryRow(context.Background(), sql).Scan(&n); err != nil {
		t.Fatal(err)
	}
	return n
}

func day(s string) time.Time {
	d, err := time.Parse("2006-01-02", s)
	if err != nil {
		panic(fmt.Sprint(err))
	}
	return d
}
