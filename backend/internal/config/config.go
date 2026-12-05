// Package config loads and validates service settings from environment variables.
package config

import (
	"errors"
	"fmt"
	"os"
	"strconv"
	"time"
)

type Config struct {
	Port          string
	DatabaseURL   string
	RedisAddr     string
	MaxAreaKm2    float64       // largest allowed AOI
	JobTimeout    time.Duration // running longer than this -> failed
	SchedulerTick time.Duration
	WatchdogTick  time.Duration
	ResultsDir    string
	HealthTimeout time.Duration
	SeedDemo      bool   // load the bundled demo areas into an empty database
	ModelVersion  string // model the worker runs (cache key): threshold_v1 | <ML_RF_VERSION>
	DistrictsDir  string // Challenge 4 results (outputs/challenge4/<name>/result.json), imported at start
	APIToken      string // when set, every /api request except /api/health needs Authorization: Bearer <token>
}

func Load() (Config, error) {
	c := Config{
		Port:          getenv("PORT", "8080"),
		DatabaseURL:   os.Getenv("DATABASE_URL"),
		RedisAddr:     getenv("REDIS_ADDR", "localhost:6379"),
		ResultsDir:    getenv("RESULTS_DIR", "/data/results"),
		HealthTimeout: 2 * time.Second,
		SeedDemo:      getenv("SEED_DEMO", "true") != "false",
		APIToken:      os.Getenv("API_TOKEN"),
		DistrictsDir:  getenv("DISTRICTS_DIR", "/data/challenge4"),
	}
	if getenv("ML_MODEL", "threshold") == "rf" {
		c.ModelVersion = getenv("ML_RF_VERSION", "rf_v1")
	} else {
		c.ModelVersion = "threshold_v1"
	}
	var err error
	if c.MaxAreaKm2, err = getFloat("MAX_AREA_KM2", 100); err != nil {
		return c, err
	}
	if c.JobTimeout, err = getDuration("JOB_TIMEOUT", 40*time.Minute); err != nil {
		return c, err
	}
	if c.SchedulerTick, err = getDuration("SCHEDULER_TICK", time.Minute); err != nil {
		return c, err
	}
	if c.WatchdogTick, err = getDuration("WATCHDOG_TICK", time.Minute); err != nil {
		return c, err
	}
	if c.DatabaseURL == "" {
		return c, errors.New("DATABASE_URL is required")
	}
	return c, nil
}

func getenv(k, def string) string {
	if v := os.Getenv(k); v != "" {
		return v
	}
	return def
}

func getFloat(k string, def float64) (float64, error) {
	v := os.Getenv(k)
	if v == "" {
		return def, nil
	}
	f, err := strconv.ParseFloat(v, 64)
	if err != nil {
		return 0, fmt.Errorf("%s: %w", k, err)
	}
	return f, nil
}

func getDuration(k string, def time.Duration) (time.Duration, error) {
	v := os.Getenv(k)
	if v == "" {
		return def, nil
	}
	d, err := time.ParseDuration(v)
	if err != nil {
		return 0, fmt.Errorf("%s: %w", k, err)
	}
	return d, nil
}
