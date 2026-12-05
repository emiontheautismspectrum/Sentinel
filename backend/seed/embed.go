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

//go:embed all:districts
var districts embed.FS

// Districts returns pre-computed Challenge 4 results rooted at "districts/<name>/result.json" (plus layers and downloads).
func Districts() fs.FS { return districts }

// DistrictsRoot is the directory inside Districts().
const DistrictsRoot = "districts"
