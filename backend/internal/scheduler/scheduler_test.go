package scheduler

import (
	"testing"
	"time"
)

func TestPeriodsUseSameDaysOneYearEarlier(t *testing.T) {
	now := time.Date(2026, 12, 5, 13, 0, 0, 0, time.UTC)
	before, after := Periods(now, 7) // short interval is widened to 30 days
	if got := after.From.Format("2006-01-02") + "/" + after.To.Format("2006-01-02"); got != "2026-11-06/2026-12-05" {
		t.Fatalf("after = %s", got)
	}
	if got := before.From.Format("2006-01-02") + "/" + before.To.Format("2006-01-02"); got != "2025-11-06/2025-12-05" {
		t.Fatalf("before = %s", got)
	}
	if !before.To.Before(after.From) {
		t.Fatal("before must end before after starts")
	}
}

func TestLongIntervalKeepsItsLength(t *testing.T) {
	_, after := Periods(time.Date(2026, 12, 5, 0, 0, 0, 0, time.UTC), 90)
	if days := int(after.To.Sub(after.From).Hours()/24) + 1; days != 90 {
		t.Fatalf("window = %d days", days)
	}
}
