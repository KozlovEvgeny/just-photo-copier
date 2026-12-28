---
name: release-version
description: >-
  Use this skill whenever the user asks to bump, release, publish, or update
  a program version (e.g. "версия X.Y.Z", "обнови релиз X.Y.Z", "release X.Y.Z",
  "выпусти версию"). Enforces the full release checklist: version bump across
  all files, documentation and built-in help updates, test verification,
  descriptive git commit, tag push, and titled GitHub Release.
---

# Version Release & Update Workflow

Follow every step below whenever releasing a new version **or updating an
existing release** (do not skip steps when re-releasing or updating a tag).

## Mandatory Checklist

1. **Bump version in all version-bearing files** (skip only if re-releasing the
   same version number):
   - Search the repository for the previous version string (e.g. `grep -rn`)
     and update every authoritative version declaration (in this project:
     `__version__` in `src/just_photo_copier/__init__.py`, plus any manifests
     if present).

2. **Bring documentation and built-in Help fully up to date**:
   - Update `README.md` (and any other user-facing docs) so all new features,
     changed defaults, and fixes since the previous release are documented.
   - Update built-in Help (`src/just_photo_copier/help_content.py`) across
     **all 6 supported locales** (`en`, `fr`, `de`, `it`, `es`, `ru`) to match
     the current behavior.

3. **Run the full test suite and verify clean state**:
   - Execute `python3 -m pytest -v` and confirm all tests pass with zero
     failures.
   - Verify no unintended files or user configuration files
     (`~/.config/just-photo-copier/config.json`) were modified.

4. **Commit with a descriptive changelog message**:
   - Stage all release changes (`git add -A`) and review `git status -s`.
   - Commit with a concise summary title plus bullet points listing the actual
     changes included in this release/update.

5. **Create or update the annotated Git tag and push**:
   - New release: `git tag -a vX.Y.Z -m "Just Photo Copier vX.Y.Z"` and
     `git push origin main vX.Y.Z`.
   - Updating an existing release:
     `git tag -fa vX.Y.Z -m "Just Photo Copier vX.Y.Z"`,
     `git push origin main`, and `git push -f origin refs/tags/vX.Y.Z`.

6. **Create or update the GitHub Release**:
   - Use `gh release create vX.Y.Z ...` (or `gh release edit vX.Y.Z ...` when
     updating an existing release).
   - **Always include a descriptive release title** matching the repository's
     convention: `vX.Y.Z — <Short Summary of Key Changes>` (never leave a bare
     version number without a summary).
   - Include structured release notes (`--notes`) covering all user-visible
     changes and test results.
   - Verify the published release title, notes, and tag pointer via
     `gh release view vX.Y.Z --json name,tagName,url`.
