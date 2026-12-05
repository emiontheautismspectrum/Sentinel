// Package seed bundles pre-computed demo areas (real Copernicus analyses) with their map layers.
package seed

import (
	"embed"
	"io/fs"
)

//go:embed seed.sql
var SQL string

//go:embed layers
var layers embed.FS

// Layers returns the demo map layers rooted at "layers/<job_id>/<name>.png".
func Layers() fs.FS { return layers }

// LayersRoot is the directory inside Layers().
const LayersRoot = "layers"
