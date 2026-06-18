# Vendored libraries

Drop `axe.min.js` (from the [axe-core](https://github.com/dequelabs/axe-core)
project, MIT licensed) into this directory to enable the in-browser
accessibility audit while remaining fully offline.

```bash
# Example (one-off, requires internet):
curl -L -o backend/vendor/axe.min.js \
  https://cdnjs.cloudflare.com/ajax/libs/axe-core/4.9.1/axe.min.js
```

When `axe.min.js` is absent, the platform automatically falls back to the
built-in BeautifulSoup accessibility analyzer in
`backend/services/accessibility_analyzer.py`.
