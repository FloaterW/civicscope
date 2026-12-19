# December 18, 2026 dependency review

The automatic proposals overlapped. This records the combinations tested
together and the remaining compatibility boundary.

| Proposal | Decision | Evidence |
| --- | --- | --- |
| #108 | Update both CodeQL steps to 4.39.7. | Both steps reference the same immutable revision. |
| #109 | Keep Playwright and its runner at 1.66.1 and update React types and PostCSS. | One Playwright installation avoids two incompatible sets of browser types. Run a clean type check after upgrades. |
| #110, #112, #115 | Use TypeScript 6.0.3, lucide-react 1.92.0 and Vitest 5.1.2 together. | The frontend job checks the whole installed dependency tree and rejects peer conflicts. |
| #111 | Regenerate both Python locks with FastAPI 0.168.1 and Uvicorn 0.57.0. | A Linux-only rebuild dropped pip and the Windows dependencies, and removed the Linux marker on uvloop. Preserve the platform markers and test both systems. |
| #113 | Pair pdfminer.six 20260107 with pdfplumber 0.11.11. | The previous pdfplumber required a different exact version. Rebuilding 110 historical reports yielded the same 2,886 published observations. |
| #114 | Keep ESLint 9.39.5 until the active plugins support the next major. | The installed import, JSX accessibility and React plugins declare support through ESLint 9. Avoid forcing installation. |
| [#118](https://github.com/FloaterW/civicscope/pull/118) | Apply [Next.js 16.5.2](https://github.com/vercel/next.js/releases/tag/v16.5.2) with its matching bundle analyzer and lint configuration. | The clean installation passed strict peer checks, the native compiler check, the dependency audit and the production build. |
| [#119](https://github.com/FloaterW/civicscope/pull/119) | Accept the 33 package updates across the two Python locks after verifying them with the mobile retry correction. | Both platforms retained their conditional packages. The hash-checked installs, audits and backend suites passed on Windows and Linux. The original [WebKit failure](https://github.com/FloaterW/civicscope/actions/runs/50399486044/job/155502812642) was reproduced with the prior backend packages. |

## What to check on the next update

1. Inspect each Python proposal. It should preserve full
   hashes, shared versions and platform conditions. The two compiler inputs
   remain under version control. Both are validated against the installed
   locks on Linux and Windows. See [lock regeneration](backend-dependency-locks.md).
2. Resolve the PDF environment on Linux with Python 3.12. The reader lock is
   part of the extraction fingerprint, so a changed reader invalidates cached
   parses. The lightweight source scan only needs the PDF lock. A full archive
   rebuild also needs [the backend runtime](../backend/requirements.txt).
   Compare rows and hashes with the [published archive](phase4-trreb.md)
   before promoting any change. Source checks do not publish automatically.
3. Run `npm ci --strict-peer-deps` and `npm ls --all` in the frontend. Check the
   three plugins and the current Next.js lint configuration before retrying
   ESLint 10. Remove the major-version deferral when their declared support
   and the clean install agree. Keep security alerts and audits enabled.
4. For failed browser jobs, inspect the first failing step and trace. Several
   independent proposals hit the same narrow-screen scroll interaction.
   Recheck the shared-link journey under delayed responses before attributing
   a UI failure to a dependency change.

## References

- [Dependabot update settings](https://docs.github.com/en/code-security/reference/supply-chain-security/dependabot-options-reference)
- [Python file pairing](https://github.com/dependabot/dependabot-core/blob/main/python/lib/dependabot/python/pip_compile_file_matcher.rb)
  and [update selection](https://github.com/dependabot/dependabot-core/blob/main/python/lib/dependabot/python/file_updater.rb)
- [uv resolution across platforms](https://docs.astral.sh/uv/concepts/resolution/)
- [pdfplumber 0.11.11 requirements](https://pypi.org/pypi/pdfplumber/0.11.11/json)
