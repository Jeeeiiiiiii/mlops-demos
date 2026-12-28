# It says OK. Can I believe it?

Small demos of machine learning systems that look fine and aren't. Each page rebuilds one problem, shows what a simple check
says, and shows what a better check says next to it.

## The web page
[`docs/`](docs/) is a plain web page: one short video per project, and a live fraud demo. Open `docs/index.html` in a browser to see it.
- **Replace a video:** save the new one under the same name in `docs/videos/`, for example `signoff.mp4`, and replace or delete `signoff.jpg`, its cover.
- **Change the text or the order:** edit [`docs/projects.js`](docs/projects.js).
- **Put it online:** GitHub repo → Settings → Pages → Deploy from a branch → `main`, `/docs`. Each video has its own link, such as `#fraud`.

## The live fraud demo
[`docs/fraud/`](docs/fraud/) plays a week of made-up card payments through the fraud model. Visitors can bring back a bug this service once
had, and see the losses climb while the health check stays green. They can open any payment to see what the model was given, or try their own.

| The same week | Frauds that got through | Lost | Honest customers stopped |
|---|---|---|---|
| With the bug | 50 of 272 | $77,907 | 24 of 11,512 |
| Fixed | 10 of 272 | $8,448 | 68 of 11,512 |

- **There is no server.** The model runs in the visitor's browser, so nothing has to wake up, and nothing a visitor types is sent anywhere.
  A test compares [`model.js`](docs/fraud/model.js) with the project's Python service: the same score for all 11,784 payments, with and without the bug.
- **The payments are made up**, by the fraud project's own generator ([`tools/live_fraud.py`](tools/live_fraud.py)), and they are easier than real
  fraud. Frauds come from every country equally, on purpose. I tried three datasets and kept the one closest to their average. The project's own
  measurement is [here](https://github.com/Jeeeiiiiiii/fraud-detection-mlops/blob/main/docs/results/healthy-but-wrong.md).
- **The map** is drawn from my own rough outlines ([`tools/world_map.py`](tools/world_map.py)), without borders.
- `python tools/check_pages.py` opens every page in Chrome, uses it like a visitor and saves pictures. `python tools/live_clip.py` records the
  example video.
- The font is Atkinson Hyperlegible Next, under the [Open Font License](docs/fonts/OFL.txt).

## The older interactive pages

| Page | It says | In fact | Project |
|---|---|---|---|
| `/fraud` | "Healthy" | The fraud model was reading scrambled inputs | [fraud-detection-mlops](https://github.com/Jeeeiiiiiii/fraud-detection-mlops) |
| `/release` | "Average score: 100%" | Three results were missing | [llmops-platform](https://github.com/Jeeeiiiiiii/llmops-platform) |
| `/settings` | "Settings are valid" | One was missing, and training crashed | [training-preflight](https://github.com/Jeeeiiiiiii/training-preflight) |
| `/scenes` | "The score went up" | The hardest scene had been left out | [replay-evaluation](https://github.com/Jeeeiiiiiii/replay-evaluation) |
| `/waiting` | "Pending" | Waiting would never have helped | [hybrid-training-platform](https://github.com/Jeeeiiiiiii/hybrid-training-platform) |
| `/failures` | "The AI failed 8 tests" | Three of them were the AI's mistakes | [llmops-platform](https://github.com/Jeeeiiiiiii/llmops-platform) |

These are my own practice projects, on made-up or public data. Every page says at the bottom what is real and what isn't.

## Run it
Python 3.12:
```
pip install -r requirements.txt
streamlit run app.py
```

## How it works
- **The pages run the projects' own code**, not a rewrite of it. [`tools/sync.py`](tools/sync.py) copies the files from one exact
  commit into `vendor/`, and `python tools/sync.py --check` fails if a copy was changed by hand. One file in there is a stand-in:
  `rag/store.py`, because the pages don't use the database.
- **The fraud page scores live** with the trained XGBoost model. The payments, and the numbers the bug produced in twelve
  restarts, were saved by [`tools/fraud_data.py`](tools/fraud_data.py).
- **Nothing a visitor types is stored.** The site has no database, no login and no tracking of its own.

## Tests
```
pip install pytest
python -m pytest
```
They open every page, click through the options and type broken settings. The live fraud demo is compared with the Python service, which needs Node.js.

## Put it online
- **Streamlit Community Cloud:** New app → this repo → `app.py` → Advanced settings → Python 3.12.
- **Render:** New → Blueprint → this repo. The settings are in [`render.yaml`](render.yaml).

All six pages together used about 230 MB of memory on Linux with Python 3.12. Both have a free plan that puts an unused site to sleep, so the first visit after
a quiet period is slow.

## Clips
[`tools/clips.py`](tools/clips.py) records the short clips for my posts, with Chrome and no video editor. The two terminal clips
replay results saved from real runs in [`tools/outputs/`](tools/outputs/); the script stops if a result isn't in there.
