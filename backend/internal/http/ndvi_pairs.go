package http

import (
	"math"
	"sort"
	"time"

	"uzspace/backend/internal/store"
)

const (
	minPairGapDays = 30 // closer dates differ mostly by weather and sun angle, not by the land
	maxPairCloud   = 60 // percent of the area without a clear observation
	ymd            = "2006-01-02"
)

type datePair struct {
	Before string `json:"before"`
	After  string `json:"after"`
	Days   int    `json:"days"`
}

// usable scenes: clear enough to compare.
func usable(scenes []store.Scene) []store.Scene {
	var out []store.Scene
	for _, s := range scenes {
		if s.CloudPct <= maxPairCloud {
			out = append(out, s)
		}
	}
	return out
}

// allowedPairs lists every (before, after) of usable scenes at least minPairGapDays apart.
func allowedPairs(scenes []store.Scene) []datePair {
	sc := usable(scenes)
	var out []datePair
	for i := range sc {
		for j := i + 1; j < len(sc); j++ {
			days := int(sc[j].Date.Sub(sc[i].Date).Hours() / 24)
			if days >= minPairGapDays {
				out = append(out, datePair{sc[i].Date.Format(ymd), sc[j].Date.Format(ymd), days})
			}
		}
	}
	return out
}

// recommend picks the pair closest to one year apart (same season) with the least cloud.
func recommend(scenes []store.Scene, pairs []datePair) *datePair {
	if len(pairs) == 0 {
		return nil
	}
	cloud := map[string]float64{}
	for _, s := range scenes {
		cloud[s.Date.Format(ymd)] = s.CloudPct
	}
	best, bestScore := 0, math.Inf(1)
	for i, p := range pairs {
		score := math.Abs(float64(p.Days)-365)/30 + (cloud[p.Before]+cloud[p.After])/20
		if score < bestScore {
			best, bestScore = i, score
		}
	}
	return &pairs[best]
}

// nearestPairs returns up to n allowed pairs closest to the requested dates.
func nearestPairs(pairs []datePair, from, to time.Time, n int) []datePair {
	dist := func(p datePair) float64 {
		b, _ := time.Parse(ymd, p.Before)
		a, _ := time.Parse(ymd, p.After)
		return math.Abs(b.Sub(from).Hours()) + math.Abs(a.Sub(to).Hours())
	}
	out := append([]datePair(nil), pairs...)
	sort.Slice(out, func(i, j int) bool { return dist(out[i]) < dist(out[j]) })
	if len(out) > n {
		out = out[:n]
	}
	return out
}
