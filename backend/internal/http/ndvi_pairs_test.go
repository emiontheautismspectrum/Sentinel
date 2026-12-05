package http

import (
	"testing"
	"time"

	"uzspace/backend/internal/store"
)

func sc(date string, cloud float64) store.Scene {
	d, _ := time.Parse(ymd, date)
	return store.Scene{Date: d, CloudPct: cloud}
}

func TestAllowedPairsRespectsGapAndCloud(t *testing.T) {
	scenes := []store.Scene{sc("2024-06-01", 5), sc("2024-06-10", 5), sc("2024-07-15", 70), sc("2024-08-01", 10)}
	got := allowedPairs(scenes)
	want := map[string]bool{"2024-06-01>2024-08-01": true, "2024-06-10>2024-08-01": true}
	if len(got) != len(want) {
		t.Fatalf("pairs: %+v", got)
	}
	for _, p := range got {
		if !want[p.Before+">"+p.After] {
			t.Errorf("unexpected pair %+v", p)
		}
	}
	for _, p := range got {
		if p.Days < minPairGapDays {
			t.Errorf("gap too small: %+v", p)
		}
	}
}

func TestRecommendPrefersOneYearAndClear(t *testing.T) {
	scenes := []store.Scene{sc("2023-06-10", 40), sc("2023-06-20", 2), sc("2024-06-12", 3), sc("2024-07-20", 0)}
	pairs := allowedPairs(scenes)
	r := recommend(scenes, pairs)
	if r == nil || r.Before != "2023-06-20" || r.After != "2024-06-12" {
		t.Fatalf("recommended %+v", r)
	}
	if recommend(nil, nil) != nil {
		t.Fatal("no scenes must give no recommendation")
	}
}

func TestNearestPairs(t *testing.T) {
	pairs := []datePair{{"2024-01-01", "2024-03-01", 60}, {"2024-06-01", "2024-08-01", 61}, {"2024-06-05", "2024-08-09", 65}}
	from, _ := time.Parse(ymd, "2024-06-04")
	to, _ := time.Parse(ymd, "2024-08-08")
	got := nearestPairs(pairs, from, to, 2)
	if len(got) != 2 || got[0].Before != "2024-06-05" {
		t.Fatalf("nearest: %+v", got)
	}
}
