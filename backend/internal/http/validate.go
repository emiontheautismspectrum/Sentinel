package http

import (
	"fmt"
	"strings"
	"time"

	"uzspace/backend/internal/store"
)

// parsePeriod parses "YYYY-MM-DD/YYYY-MM-DD" (inclusive range).
func parsePeriod(s string) (store.Period, error) {
	parts := strings.Split(s, "/")
	if len(parts) != 2 {
		return store.Period{}, fmt.Errorf("period must look like 2024-06-01/2024-08-31")
	}
	from, err := time.Parse("2006-01-02", parts[0])
	if err != nil {
		return store.Period{}, fmt.Errorf("bad start date %q", parts[0])
	}
	to, err := time.Parse("2006-01-02", parts[1])
	if err != nil {
		return store.Period{}, fmt.Errorf("bad end date %q", parts[1])
	}
	if to.Before(from) {
		return store.Period{}, fmt.Errorf("period end is before its start")
	}
	return store.Period{From: from, To: to}, nil
}

func formatPeriod(p store.Period) string {
	return p.From.Format("2006-01-02") + "/" + p.To.Format("2006-01-02")
}

// validatePeriods requires "before" to end before "after" starts.
func validatePeriods(before, after store.Period) error {
	if before.From.Year() < 2015 || after.From.Year() < 2015 {
		return fmt.Errorf("periods must start in 2015 or later (Sentinel-2 L2A coverage)")
	}
	if !before.To.Before(after.From) {
		return fmt.Errorf("period_before must end before period_after starts")
	}
	return nil
}

func validSource(s string) bool { return s == "copernicus" || s == "local" }
