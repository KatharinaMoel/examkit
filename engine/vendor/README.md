# Files from other projects

The pages carry these files themselves, so that a visit sends nothing to a font or script server.
All of them come unchanged from the npm registry, checked against its integrity hash on 2027-01-01.

| File | Package | Licence |
|---|---|---|
| `mermaid.min.js` | `mermaid@11.17.2` | MIT, `mermaid-LICENSE.txt` |
| `fonts/atkinson-hyperlegible-*` | `@fontsource/atkinson-hyperlegible@5.3.1` | OFL 1.1, `fonts/atkinson-hyperlegible-OFL.txt` |
| `fonts/ibm-plex-mono-*` | `@fontsource/ibm-plex-mono@5.3.2` | OFL 1.1, `fonts/ibm-plex-mono-OFL.txt` |

Update: `npm pack <package>@<version>`, compare the hash with `npm view <package>@<version> dist.integrity`, copy the file,
then correct this table and `MERMAID_CDN` in `engine/template/index.html`. Nothing reports a new version or a security fix by
itself, so run `npm audit` on these versions now and then. Known on 2027-01-01: GHSA-238p-pmpm-9mq7 (low) in the KaTeX inside Mermaid;
it needs hostile formulas in a diagram, and the diagrams come only from our own notes.
