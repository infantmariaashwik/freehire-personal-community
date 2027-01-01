package sources

import (
	"context"
	"os"
	"testing"
)

func TestFreehireAPILive(t *testing.T) {
	if os.Getenv("FREEHIRE_API_LIVE_TEST") != "1" {
		t.Skip("Live API test disabled")
	}

	jobs, err := NewFreehireAPI().Fetch(
		context.Background(),
		CompanyEntry{Board: "fr-product"},
	)

	if err != nil {
		t.Fatal(err)
	}

	if len(jobs) == 0 {
		t.Fatal("No jobs received")
	}

	t.Logf("Total jobs: %d", len(jobs))
	t.Logf("First job: %s — %s", jobs[0].Title, jobs[0].Company)
	t.Logf("Description length: %d", len(jobs[0].Description))
}
