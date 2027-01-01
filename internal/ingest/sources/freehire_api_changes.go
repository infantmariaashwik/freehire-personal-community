package sources

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"net/url"
	"os"
	"time"
)

func (s *freehireAPI) fetchChanges(ctx context.Context, emit func(Job)) error {
	path := os.Getenv("FREEHIRE_PENDING_CHANGES_FILE")
	if path == "" {
		return fmt.Errorf("pending changes file not configured")
	}

	content, err := os.ReadFile(path)
	if err != nil {
		return err
	}

	var batch struct {
		Events []struct {
			PublicSlug string `json:"public_slug"`
			Kind string `json:"kind"`
		} `json:"events"`
	}

	if err := json.Unmarshal(content, &batch); err != nil {
		return err
	}

	for _, event := range batch.Events {
		if event.PublicSlug == "" {
			return fmt.Errorf("missing job identifier")
		}

		switch event.Kind {
		case "closed", "opened", "reopened":
		default:
			return fmt.Errorf("unsupported change: %s", event.Kind)
		}
	}

	for _, event := range batch.Events {
		if err := ctx.Err(); err != nil {
			return err
		}

		if event.Kind == "closed" {
			emit(Job{ExternalID: event.PublicSlug, Removed: true})
		} else {
			j, err := s.fetchChangedJob(ctx, event.PublicSlug)
			if err != nil {
				return err
			}
			emit(j)
		}

		log.Printf("freehireapi: processed %s for %s",
			event.Kind, event.PublicSlug)
	}

	return nil
}

func (s *freehireAPI) fetchChangedJob(ctx context.Context, slug string) (Job, error) {
	select {
	case <-ctx.Done():
		return Job{}, ctx.Err()
	case <-time.After(500 * time.Millisecond):
	}

	endpoint := "https://freehire.me/api/v1/jobs/" + url.PathEscape(slug)
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return Job{}, err
	}

	req.Header.Set("User-Agent", "FreeHire-Personal-Sync/0.1")

	resp, err := s.client.Do(req)
	if err != nil {
		return Job{}, err
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		return Job{}, fmt.Errorf("job refresh failed: HTTP %d Retry-After=%q", resp.StatusCode, resp.Header.Get("Retry-After"))
	}

	var result struct {
		Data map[string]any `json:"data"`
	}

	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return Job{}, err
	}

	if result.Data["public_slug"] != slug {
		return Job{}, fmt.Errorf("unexpected job identifier")
	}

	if closed, ok := result.Data["closed_at"].(string); ok && closed != "" {
		return Job{ExternalID: slug, Removed: true}, nil
	}

	return freehireAPIMapJob(result.Data)
}
