package http

import "testing"

func TestParsePeriod(t *testing.T) {
	if _, err := parsePeriod("2024-06-01/2024-08-31"); err != nil {
		t.Fatal(err)
	}
	for _, bad := range []string{"", "2024-06-01", "2024-08-31/2024-06-01", "x/y"} {
		if _, err := parsePeriod(bad); err == nil {
			t.Errorf("expected error for %q", bad)
		}
	}
}

func TestValidatePeriods(t *testing.T) {
	b, _ := parsePeriod("2024-06-01/2024-08-31")
	a, _ := parsePeriod("2025-06-01/2025-08-31")
	if err := validatePeriods(b, a); err != nil {
		t.Fatal(err)
	}
	if err := validatePeriods(a, b); err == nil {
		t.Fatal("expected error when before is after")
	}
}

func TestValidatePeriodsRejectsPreSentinelYears(t *testing.T) {
	old, err := parsePeriod("0008-06-01/0008-08-31") // a typo of 2008, seen in a real history row
	if err != nil {
		t.Fatal(err)
	}
	a, _ := parsePeriod("2025-06-01/2025-08-31")
	if err := validatePeriods(old, a); err == nil {
		t.Fatal("expected error for a period before 2015")
	}
}
