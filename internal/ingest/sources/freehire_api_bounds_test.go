package sources

import (
    "context"
    "encoding/json"
    "fmt"
    "io"
    "net/http"
    "strconv"
    "strings"
    "testing"
)

type freehireBoundsTransport func(*http.Request) (*http.Response, error)

func (f freehireBoundsTransport) RoundTrip(r *http.Request) (*http.Response, error) {
    return f(r)
}

func TestFreehireAPIBoundedImport(t *testing.T) {
    var offsets, limits []int
    client := &http.Client{Transport: freehireBoundsTransport(func(r *http.Request) (*http.Response, error) {
        q := r.URL.Query()
        if q.Get("countries") != "FR,BE" || q.Get("posted_within_days") != "30" || q.Get("salary_min") != "50000" {
            t.Errorf("wrong filters: %v", q)
        }
        offset, _ := strconv.Atoi(q.Get("offset"))
        limit, _ := strconv.Atoi(q.Get("limit"))
        offsets = append(offsets, offset)
        limits = append(limits, limit)
        if offset+limit > 10000 || limit > 100 {
            t.Fatalf("refused page: offset=%d limit=%d", offset, limit)
        }
        rows := make([]map[string]any, 0, limit)
        for i := 0; i < limit; i++ {
            rows = append(rows, map[string]any{"public_slug": fmt.Sprintf("job-%d", offset+i), "title": "Engineer"})
        }
        body, err := json.Marshal(map[string]any{
            "data": rows,
            "meta": map[string]any{"total": 14962, "limit": limit, "offset": offset},
        })
        if err != nil {
            return nil, err
        }
        return &http.Response{StatusCode: http.StatusOK, Header: make(http.Header), Body: io.NopCloser(strings.NewReader(string(body)))}, nil
    })}
    adapter := &freehireAPI{client: client}
    jobs, err := adapter.fetchSearch(context.Background(), map[string]string{
        "countries": "FR,BE", "posted_within_days": "30", "salary_min": "50000",
        "salary_currency": "EUR",
    }, 150)
    if err != nil {
        t.Fatal(err)
    }
    if len(jobs) != 150 || len(offsets) != 2 || offsets[0] != 0 || offsets[1] != 100 || limits[0] != 100 || limits[1] != 50 {
        t.Fatalf("jobs=%d offsets=%v limits=%v", len(jobs), offsets, limits)
    }
    if _, err := adapter.fetchSearch(context.Background(), nil, 10001); err == nil {
        t.Fatal("expected rejection of an over-depth cap")
    }
    if len(offsets) != 2 {
        t.Fatal("invalid cap made another request")
    }
}
