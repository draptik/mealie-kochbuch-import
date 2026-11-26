# mealie-kochbuch-import

Bulk import of photographed cookbooks from Immich into Mealie. Why and how:
`docs/strategie.md` (German). Usage: `README.md` (German). Code, comments and this file
are in English; user-facing CLI output and the review page are German.

## Conventions

- Commit subject: `<gitmoji> <type>(<scope>): <subject>` (e.g. `✨ feat(group): ...`,
  `📝 docs: ...`). No AI/Claude attribution, no Co-Authored-By trailer, no Claude-Session link.
- Never read, write or print `.env` - the user fills in API keys themselves.
- `data/` (page photos, analyses) is gitignored and must stay local; only Immich preview
  images go to OpenAI.
- Tooling via mise (`mise.toml`: Python, uv, tasks). Setup: `mise run setup`.
- Check: `mise run check` (pytest + ruff check + ruff format --check); `mise run fmt` fixes.
- `tests/test_group.py` covers the grouping logic offline with a fake vision model - extend it
  when changing `group.py`, no API calls in tests.

## Status (2026-11-26)

- Pilot pipeline done: `fetch` (Immich album -> previews), `analyze` (vision model per page,
  cached in `data/<album>/analysis/`), `group` (recipes + photo matching -> `review.html`,
  `recipes.csv`).
- **Not yet run against real Immich or OpenAI.** First real run: user creates the album and
  keys, runs `fetch` + `analyze --limit 10`; then check the analysis JSON (page numbers, page
  types) before analysing the whole album.
- Next: tune heuristics from pilot results (e.g. fixed per-book layout "photo always left"),
  then the import step: Mealie API, tags `Buch: <album>` + `ungeprüft`, page number in notes,
  local crop of the recipe image, `recipes.csv` as input (user corrections win).

## Verified API facts

- Immich v3.4.2 (homelab): album assets via `POST /api/search/metadata` with
  `filter.albumIds.any` and cursor pagination (`AlbumResponseDto` has no assets list in v3;
  top-level `albumIds` is deprecated). Preview: `GET /api/assets/{id}/thumbnail?size=preview`.
  Key permissions: `album.read`, `asset.read`, `asset.view`. Header `x-api-key`.
- Mealie v3.31.0 (homelab): `POST /api/recipes/create/ai` accepts several images
  (`/create/image` is deprecated). The image cropper exists only in the AI-import dialog
  (first image = cover); an existing recipe's image can only be replaced by upload/URL.
- OpenAI: model `gpt-6-luna` ($0.10/$0.50 per 1M tokens), project `mealie`, prepaid $5,
  auto-recharge off. One two-image UI import cost ~8 requests / 25k tokens / ~$0.01.
- Mealie's AI features need an OpenAI key configured in Mealie (part of the Mealie installation).
