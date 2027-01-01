package sources

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// Replaces the exact bug observed in the Mac pilot: decoding a new search
// into an already-populated map silently retained the old category=product.
func TestFreehireAPIConfiguredFilters(t *testing.T) {
	config := filepath.Join(t.TempDir(), "searches.json")
	err := os.WriteFile(config, []byte(`[
		{"name":"AI","filters":{"countries":"FR,BE","q":"AI engineer"},"max_results":1},
		{"name":"Product","filters":{"countries":"DE","category":"product"},"max_results":1}
	]`), 0600)
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv("FREEHIRE_SEARCHES_FILE", config)
	t.Setenv("FREEHIRE_SYNC_MODE", "full")
	requests := 0
	adapter := &freehireAPI{client: &http.Client{Transport: freehireBoundsTransport(func(r *http.Request) (*http.Response, error) {
		requests++
		q := r.URL.Query()
		switch requests {
		case 1:
			if q.Has("category") || q.Get("countries") != "FR,BE" || q.Get("q") != "AI engineer" {
				t.Fatalf("unexpected first filters: %v", q)
			}
		case 2:
			if q.Get("category") != "product" || q.Get("countries") != "DE" || q.Has("q") {
				t.Fatalf("unexpected second filters: %v", q)
			}
		default:
			t.Fatal("unexpected extra request")
		}
		body := fmt.Sprintf(`{"data":[{"public_slug":"job-%d","title":"Test"}],"meta":{"total":1,"limit":1,"offset":0}}`, requests)
		return &http.Response{StatusCode: 200, Header: make(http.Header), Body: io.NopCloser(strings.NewReader(body))}, nil
	})}}
	jobs, err := adapter.Fetch(context.Background(), CompanyEntry{Board:"fr-product"})
	if err != nil || len(jobs) != 2 || requests != 2 {
		t.Fatalf("jobs=%d requests=%d error=%v", len(jobs), requests, err)
	}
	t.Setenv("FREEHIRE_SEARCHES_FILE", "")
	if _, err := adapter.Fetch(context.Background(), CompanyEntry{Board:"fr-product"}); err == nil || requests != 2 {
		t.Fatal("expected an explicit configuration error without any API request")
	}
}
