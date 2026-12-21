# Release verification — 2026-12-21

- Input ZIP SHA-256: `f5cb23c60f8ce61b11de3ed78c724869745e640e7311320df3032503b1f7e485`; matched, ZIP integrity passed.
- Baseline tests: 8/8 independently passed. Upgraded test suite: 15/15 passed (URL, duration, persistence/recovery, auth owner isolation, limits, captions, real MP4 and synchronized non-silent narration).
- Real live GitHub scanner: `CodesbyFebin/Codeo-` returned 2 files, README and LICENSE, correctly no CI/tests detected before upgrade.
- Authenticated HTTP smoke: 30.000s H.264 (libx264) and VP9/Opus WebM; all downloadable artifact hashes verified, cross-owner and anonymous denied, restart persistence and deletion passed. Fixture metadata is labelled, not a live scan.
- Blender 4.3.2 rendered actual still scene backgrounds and a complete narrated 30.000s H.264/AAC video. SHA-256 `d33291c5eadc3677b0f2163aec6946213e5d109674a2d10fec2eaf6016be6a39`. Fixture metadata used.
- Studio JS syntax passed. Local Playwright smoke attempted but system Chromium launcher lacked actual executable; workflow includes installation and browser test.
- No external AI or Sarvam live test, Docker build, public hosting or deployment certificate validation performed here.
