package store

import (
	"os"
	"path/filepath"
	"testing"
	"testing/fstest"
)

func TestCopyLayersCopiesAndKeepsExisting(t *testing.T) {
	src := fstest.MapFS{
		"layers/job1/before_rgb.png": {Data: []byte("new-before")},
		"layers/job1/after_rgb.png":  {Data: []byte("new-after")},
	}
	dest := t.TempDir()
	existing := filepath.Join(dest, "job1", "before_rgb.png")
	if err := os.MkdirAll(filepath.Dir(existing), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(existing, []byte("old"), 0o644); err != nil {
		t.Fatal(err)
	}

	if err := CopyLayers(src, "layers", dest); err != nil {
		t.Fatal(err)
	}
	if b, _ := os.ReadFile(existing); string(b) != "old" {
		t.Fatalf("existing file was overwritten: %q", b)
	}
	if b, _ := os.ReadFile(filepath.Join(dest, "job1", "after_rgb.png")); string(b) != "new-after" {
		t.Fatalf("missing file was not copied: %q", b)
	}
}
