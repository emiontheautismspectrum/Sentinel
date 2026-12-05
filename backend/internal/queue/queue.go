// Package queue wraps the Redis client used for the job queue and cache.
package queue

import (
	"context"
	"encoding/json"
	"fmt"
	"time"

	"github.com/redis/go-redis/v9"
)

const AnalysisList = "jobs:analysis"

type Queue struct {
	rdb *redis.Client
}

func New(addr string) *Queue {
	return &Queue{rdb: redis.NewClient(&redis.Options{Addr: addr})}
}

func (q *Queue) Close() error { return q.rdb.Close() }

func (q *Queue) Ping(ctx context.Context) error { return q.rdb.Ping(ctx).Err() }

// Message is the only payload Redis carries; the worker reads everything else from PostgreSQL.
type Message struct {
	JobID string `json:"job_id"`
	Type  string `json:"type"`
}

func (q *Queue) PushAnalysis(ctx context.Context, jobID string) error {
	return q.push(ctx, Message{JobID: jobID, Type: "analysis"})
}

// PushNDVI queues an NDVI task (change zones or plots); the worker reads the task from PostgreSQL.
func (q *Queue) PushNDVI(ctx context.Context, taskID string) error {
	return q.push(ctx, Message{JobID: taskID, Type: "ndvi"})
}

func (q *Queue) push(ctx context.Context, m Message) error {
	b, err := json.Marshal(m)
	if err != nil {
		return err
	}
	if err := q.rdb.LPush(ctx, AnalysisList, b).Err(); err != nil {
		return fmt.Errorf("lpush: %w", err)
	}
	return nil
}

// Cache helpers for hot responses.
func (q *Queue) CacheGet(ctx context.Context, key string) ([]byte, bool) {
	b, err := q.rdb.Get(ctx, key).Bytes()
	if err != nil {
		return nil, false
	}
	return b, true
}

// CacheSet stores a response body; failures are ignored on purpose (the cache is optional, PostgreSQL is the source of truth).
func (q *Queue) CacheSet(ctx context.Context, key string, body []byte, ttl time.Duration) {
	_ = q.rdb.Set(ctx, key, body, ttl).Err()
}

// PurgeCache deletes cached responses whose key starts with prefix (used after district results are re-imported).
func (q *Queue) PurgeCache(ctx context.Context, prefix string) {
	iter := q.rdb.Scan(ctx, 0, prefix+"*", 100).Iterator()
	for iter.Next(ctx) {
		_ = q.rdb.Del(ctx, iter.Val()).Err()
	}
}
