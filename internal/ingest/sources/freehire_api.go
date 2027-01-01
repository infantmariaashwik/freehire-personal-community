package sources

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"log"
	"os"
	"strings"
	"sync"
	"time"
)

type freehireAPI struct {
	client *http.Client
	mu     sync.Mutex
}

func NewFreehireAPI() Source {
	return &freehireAPI{
		client: &http.Client{Timeout: 45 * time.Second},
	}
}

func (*freehireAPI) Provider() string {
	return "freehireapi"
}

func (*freehireAPI) Aggregator() {}

func (*freehireAPI) SelfClosing() {}


type freehireSearch struct {
	Name string `json:"name"`
	Filters map[string]string `json:"filters"`
	MaxResults int `json:"max_results"`
}


func (s *freehireAPI) Fetch(ctx context.Context, e CompanyEntry) ([]Job, error) {
	var jobs []Job
	err := s.FetchStream(ctx, e, func(j Job) {
		jobs = append(jobs, j)
	})
	return jobs, err
}

func (s *freehireAPI) FetchStream(ctx context.Context, e CompanyEntry, emit func(Job)) error {
	s.mu.Lock()
	defer s.mu.Unlock()

	if os.Getenv("FREEHIRE_SYNC_MODE") == "changes-only" {
		return s.fetchChanges(ctx, emit)
	}


	var searches []freehireSearch

	if path := os.Getenv("FREEHIRE_SEARCHES_FILE"); path != "" {
		content, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		if err := json.Unmarshal(content, &searches); err != nil {
			return err
		}
	}

	if len(searches) == 0 {
		return fmt.Errorf("no searches configured")
	}

	seen := map[string]bool{}

	for _, search := range searches {
		if len(search.Filters) == 0 {
			return fmt.Errorf("empty search filters: %s", search.Name)
		}

		log.Printf("freehireapi: starting search %s", search.Name)

		filters := make(map[string]string)
		for key, value := range search.Filters {
			filters[key] = value
		}

		if os.Getenv("FREEHIRE_SYNC_MODE") == "incremental" {
			filters["open_within_days"] = "1"
		}

		maxResults := search.MaxResults
        if maxResults == 0 {
            maxResults = 10000 // legacy configurations, always respect API page depth
        }
        jobs, err := s.fetchSearch(ctx, filters, maxResults)
		if err != nil {
			return fmt.Errorf("%s: %w", search.Name, err)
		}

		for _, j := range jobs {
			if !seen[j.ExternalID] {
				seen[j.ExternalID] = true
				emit(j)
			}
		}

		log.Printf("freehireapi: completed %s, received %d jobs", search.Name, len(jobs))
	}

	return nil
}

func (s *freehireAPI) fetchSearch(ctx context.Context, filters map[string]string, maxResults int) ([]Job, error) {
    if maxResults < 1 || maxResults > 10000 {
        return nil, fmt.Errorf("invalid max_results: expected 1 to 10000")
    }
	var jobs []Job
	seen := map[string]bool{}
	firstTotal, lastTotal, rows := 0, 0, 0
	defer func() {
		log.Printf("freehireapi: pagination: first_total=%d last_total=%d rows=%d unique=%d duplicates=%d", firstTotal, lastTotal, rows, len(jobs), rows-len(jobs))
	}()

	for offset := 0; offset < maxResults; offset += 100 {
        pageSize := min(100, maxResults-offset)
		{
			select {
			case <-ctx.Done():
				return nil, ctx.Err()
			case <-time.After(500 * time.Millisecond):
			}
		}

		params := url.Values{}
		for key, value := range filters {
			switch key {
			case "countries", "regions", "cities", "metros", "category",
				"seniority", "employment_type", "work_mode", "skills",
				"domains", "source", "source_type", "q",
				"salary_min", "salary_max", "salary_currency", "salary_period", "visa_sponsorship",
                "experience_years_min", "experience_years_max", "experience_include_unspecified",
                "english_level", "posting_language", "education_level", "company_type", "company_size",
                "relocation", "posted_within_days", "open_within_days":
				params.Set(key, value)
			default:
				return nil, fmt.Errorf("unsupported filter: %s", key)
			}
		}
		params.Set("sort", "posted_at")
		params.Set("order", "desc")
		params.Set("limit", fmt.Sprint(pageSize))
		params.Set("offset", fmt.Sprint(offset))

		endpoint := "https://freehire.me/api/v1/agent/jobs/search?" + params.Encode()

		req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
		if err != nil {
			return nil, err
		}

		req.Header.Set("User-Agent", "FreeHire-Personal-Sync/0.1")
		resp, err := s.client.Do(req)
		if err != nil {
			return nil, err
		}

		if resp.StatusCode != http.StatusOK {
			resp.Body.Close()
			return nil, fmt.Errorf("FreeHire API: HTTP %d Retry-After=%q", resp.StatusCode, resp.Header.Get("Retry-After"))
		}

		var page struct {
			Data []map[string]any `json:"data"`
			Meta struct {
				Total int `json:"total"`
                Limit int `json:"limit"`
                Offset int `json:"offset"`
                IgnoredParams []json.RawMessage `json:"ignored_params"`
                IgnoredValues []json.RawMessage `json:"ignored_values"`
			} `json:"meta"`
		}

		err = json.NewDecoder(resp.Body).Decode(&page)
		resp.Body.Close()

		if err != nil {
			return nil, err
		}

		
        if len(page.Meta.IgnoredParams) > 0 || len(page.Meta.IgnoredValues) > 0 {
            return nil, fmt.Errorf("API ignored one or more configured filters")
        }

        if page.Meta.Limit != pageSize || page.Meta.Offset != offset {
            return nil, fmt.Errorf("unexpected pagination metadata")
        }

        if offset == 0 { firstTotal = page.Meta.Total }
        lastTotal = page.Meta.Total
        if offset == 0 && page.Meta.Total > maxResults {
            log.Printf("freehireapi: bounded import: %d matching, reading at most %d results", page.Meta.Total, maxResults)
        }
        if len(page.Data) > pageSize {
            return nil, fmt.Errorf("API returned more records than requested")
        }

		for _, item := range page.Data {
			rows++
			j, err := freehireAPIMapJob(item)
			if err != nil {
				return nil, err
			}
			if !seen[j.ExternalID] {
				seen[j.ExternalID] = true
				jobs = append(jobs, j)
			}
		}

		if offset+pageSize >= page.Meta.Total || offset+pageSize >= maxResults {
			return jobs, nil
		}

		if len(page.Data) == 0 {
			return nil, fmt.Errorf("unexpected empty page")
		}
	}

	return jobs, nil
}


func freehireAPIMapJob(item map[string]any) (Job, error) {
	get := func(key string) string {
		v, _ := item[key].(string)
		return v
	}

	id := get("public_slug")
	if id == "" {
		return Job{}, fmt.Errorf("missing public_slug")
	}

	link := get("url")
	if link == "" {
		link = get("apply_url")
	}
	if link == "" {
		link = "https://freehire.me/jobs/" + url.PathEscape(id)
	}


	enrichment, _ := item["enrichment"].(map[string]any)

	enriched := func(key string) string {
		v, _ := enrichment[key].(string)
		return v
	}

	number := func(key string) *int {
		v, ok := enrichment[key].(float64)
		if !ok || v < 0 || v > 1000000000 {
			return nil
		}
		n := int(v)
		return &n
	}

	choose := func(values ...string) string {
		for _, v := range values {
			if v != "" {
				return v
			}
		}
		return ""
	}

	list := func(key string) []string {
		var values []string
		if items, ok := item[key].([]any); ok {
			for _, value := range items {
				if text, ok := value.(string); ok {
					values = append(values, text)
				}
			}
		}
		return values
	}

	j := Job{
		ExternalID: id,
		URL: link,
		Title: get("title"),
		Company: get("company"),
		Location: get("location"),
		Description: get("description"),
		Category: choose(get("category"), enriched("category")),
		WorkMode: get("work_mode"),
		Seniority: choose(enriched("seniority"), get("experience_level")),
		EmploymentType: choose(get("employment_type"), enriched("employment_type")),
		Skills: list("skills"),
		Countries: list("countries"),
		Engagement: list("engagement"),
		SalaryMin: number("salary_min"),
		SalaryMax: number("salary_max"),
		SalaryCurrency: enriched("salary_currency"),
		SalaryPeriod: enriched("salary_period"),
		ExperienceYearsMin: number("experience_years_min"),
		EducationLevel: choose(get("education_level"), enriched("education_level")),
		EnglishLevel: enriched("english_level"),
	}

	if posted, err := time.Parse(time.RFC3339Nano, get("posted_at")); err == nil {
		j.PostedAt = &posted
	}

	j.Remote = strings.EqualFold(j.WorkMode, "remote")
	return j, nil
}
