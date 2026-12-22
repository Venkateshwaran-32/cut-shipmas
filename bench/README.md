# Label benchmark

Copy `snacks/labels.example.json` to `snacks/labels.json`, then add one entry per packaged food photo using the calories printed on the pack for the pictured portion. Replace the `null` example with the real label reading before running.

Shoot the whole package front and nutrition panel in even light, with the calorie value legible and the pictured serving clear. Avoid glare, cropping, filters, and extra foods in frame. Use one JPEG, PNG, or WebP photo per entry.

Run `python bench.py bench/snacks --dry-run` to check the setup, then `python bench.py bench/snacks`. Results go to `bench/results.json`. A later run resumes missing photo and contestant pairs; use `--force` to rerun all selected pairs or `--only qwen4-max local` to limit contestants. The tool skips contestants without configured keys.
