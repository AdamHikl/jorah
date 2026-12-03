# Director fixtures (ADR 0016 steps 6a/6b)

Hand-written seams for take `t-demo`, slug `demo-video`. Owner: WP-A (plugins/jorah-video). Other packages read them and never edit them. Tests find this folder by walking up to `justfile`, else skip with "shared fixtures are not deployed".

| File | What | Readers |
|---|---|---|
| `demo-video.txt`, `plan.md`, `steps/*.json` | The director's workspace files: the script (8 non-blank lines), the plan with its 9 fixed headings (Proof covers every number in `steps/pack.json`), the five step files | plugin (video_apply), pack v2 |
| `phrases.json` | The take's edit/phrases.json the requests were written against (9 phrases, clips c1 and c2) | plugin, worker, roughcut tests |
| `requests/*` | What video_apply/video_music write (A to B): selection, overlays + script.txt, the thumbnail set, the music brief and pick, the plan marker | worker (WP-B) |
| `render.json` | A marker take's render: chapters, the 3-thumbnail set, no music | plugin, pack, studiod |
| `render-thumbnail-set.json` | A set render without chapters (no marker) | studiod store test, shapeTake |
| `render-today.json` | The shape publish writes today: default cut, no thumbnail, no chapters | pack v1, iron-rule checks |
| `evidence/plan-check.json` | plan-check@1 for render.json (3 overlays, 3 thumbnails, 0 music cues, 3 chapters) | plugin (video_review), worker tests |
| `evidence/plan-check-unknown.json` | The same with "unknown" script and overlay counts (no script sha, no overlay request) | plugin, worker tests |
| `evidence/contact.json`, `evidence/contact/*.jpg` | An excerpt of contact-sheet@1: 3 of the 12 stills the 2.9 rules give this take (hook, overlay, chapter), so the NN numbering is not the worker's; 8x8 grey JPEGs | plugin (video_review), worker tests |
| `state.json` | A worker@1 state whose t-demo entry has `music` and `plan_check` | plugin (video_status, video_review) |
| `text-rules.json` | Inputs and verdicts for the text rules of contract 2.0, plus number tokens | plugin, pack, worker |
| `overlay-rules.json` | Overlays-step cases (2.2): each allowed type at and over its caps, anchors, before_after shapes, node and line counts, odd types. `verdict`/`reason` are the plugin's; `both: true` marks a refusal roughcut's `overlays.load` shares (each "ok" case must load there); `both: false` is refused by the plugin only, by design | plugin, roughcut |
| `selection-rules.json` | Cut-step selections and the plugin's and worker's verdicts (2.1). "Two chapters in one segment" is refused by the plugin only: selection.normalise is unchanged (4.3, the iron rule) | plugin, worker |

In `state.json` and the render files, `cut.sha256` and the request-file `inputs` are the real shas the worker computes from these fixtures; `inputs.take`, the master and thumbnail shas and the other hashes are sha256 of short placeholder strings, not of real files. Times are seconds in the final cut.
