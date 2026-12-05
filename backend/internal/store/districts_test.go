package store

import (
	"os"
	"strings"
	"testing"
)

func TestCheckDistrictDocAgainstRealExamples(t *testing.T) {
	for file, name := range map[string]string{
		"../../../docs/examples/result_v1.1_challenge4.json":        "zaamin",
		"../../../docs/examples/result_v1.1_challenge4_annual.json": "uz_control_ugam",
	} {
		b, err := os.ReadFile(file)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := checkDistrictDoc(name, b); err != nil {
			t.Errorf("%s: %v", file, err)
		}
	}
}

func TestCheckDistrictDocRejects(t *testing.T) {
	cases := map[string]string{
		"not json":      `{`,
		"v1.0":          `{"stats":{},"polygons":{},"layers":{},"area":{"name":"x"}}`,
		"missing parts": `{"schema_version":"1.1","stats":{}}`,
		"wrong name":    `{"schema_version":"1.1","stats":{},"polygons":{},"layers":{},"area":{"name":"other"}}`,
	}
	for what, doc := range cases {
		if _, err := checkDistrictDoc("x", []byte(doc)); err == nil {
			t.Errorf("%s: accepted", what)
		}
	}
	if _, err := checkDistrictDoc("x", []byte(`{"schema_version":"1.1","stats":{},"polygons":{},"layers":{},"area":{"name":"x"}}`)); err != nil {
		t.Errorf("valid minimal document rejected: %v", err)
	}
}

func TestValidDistrictName(t *testing.T) {
	for _, ok := range []string{"zaamin", "uz_control_ugam", "a-b", "d1"} {
		if !ValidDistrictName(ok) {
			t.Errorf("%q rejected", ok)
		}
	}
	for _, bad := range []string{"", "../etc", "A", "a/b", ".hidden", strings.Repeat("a", 65)} {
		if ValidDistrictName(bad) {
			t.Errorf("%q accepted", bad)
		}
	}
}
