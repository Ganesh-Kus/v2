# Taste Profile

- Prefers using custom scripts in `scripts/` for broker connectivity checks and operational tasks, rather than writing ad-hoc code or relying on the test suite. Confidence: 0.85
- Prefers using the root `.env.local` (`/Users/apple/Downloads/Trade_XV2/.env.local`) as the canonical credential source for all broker tools and scripts, not the v2-specific one at `v2/.env.local`. Confidence: 0.95
- Env file resolution must be anchored to the project root (`/Users/apple/Downloads/Trade_XV2`), not relative to CWD, because running from `v2/` picks up the mock `v2/.env.local` instead of the real root one. Confidence: 0.9
