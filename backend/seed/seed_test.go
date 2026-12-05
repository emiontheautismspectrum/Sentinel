package seed

import (
	"io/fs"
	"strings"
	"testing"
)

func TestBundledSeedIsConsistent(t *testing.T) {
	if !strings.Contains(SQL, "INSERT INTO public.aoi") || !strings.Contains(SQL, "INSERT INTO public.analysis_result") {
		t.Fatal("seed.sql must contain areas and results")
	}
	n := 0
	err := fs.WalkDir(Layers(), LayersRoot, func(p string, d fs.DirEntry, err error) error {
		if err == nil && !d.IsDir() && strings.HasSuffix(p, ".png") {
			n++
		}
		return err
	})
	if err != nil || n == 0 || n%3 != 0 {
		t.Fatalf("expected before/after/mask PNGs per job, got %d (err %v)", n, err)
	}
}
