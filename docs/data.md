# Data

## Nutrition5k (public benchmark)

- **Source:** Nutrition5k, Google Research: https://github.com/google-research-datasets/Nutrition5k
- **License:** Creative Commons Attribution 4.0 ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)), as stated in the dataset README.
- **What it is:** about 5,000 plates from cafeterias in California. Each plate's totals for calories, mass, fat, carbs and protein are computed from weighed ingredients and the USDA nutrient database, with per-ingredient breakdowns. About 3,500 plates also have overhead RGB-D images from a fixed camera rig.
- **What this repo uses:** the overhead RGB image (`imagery/realsense_overhead/<dish>/rgb.png`) of 150 plates from the official RGB test split and 50 from the train split, sampled as described in [eval-method.md](eval-method.md); their dish-level totals from `metadata/dish_metadata_cafe1.csv` and `metadata/dish_metadata_cafe2.csv`; and the split files `dish_ids/splits/rgb_test_ids.txt` and `rgb_train_ids.txt`.
- **How it is fetched:** `python -m eval.fetch_n5k`, in stages, from the dataset's public Google Cloud Storage bucket. Files land in the git-ignored `data/n5k/`, and each one is checked against the bucket's md5 before it is kept. The full dataset archive is never requested.
- **What this repo stores:** no Nutrition5k images or metadata files. It stores the sample manifests (`eval/manifests/n5k_dev.csv` and `n5k_test.csv`: dish ID, plate-group ID, image size and md5), the exclusion list (`n5k_exclusions.csv`: dish ID and reason) and aggregate results.
- **Known bias,** in the dataset authors' words: "The dataset does not cover all food cuisines, as it was only collected in a few select cafeterias in California, USA."

Citation:

```bibtex
@inproceedings{thames2021nutrition5k,
  title     = {Nutrition5k: Towards Automatic Nutritional Understanding of Generic Food},
  author    = {Thames, Quin and Karpur, Arjun and Norris, Wade and Xia, Fangting and Panait, Liviu and Weyand, Tobias and Sim, Jack},
  booktitle = {Proceedings of the IEEE/CVF Conference on Computer Vision and Pattern Recognition},
  pages     = {8903--8911},
  year      = {2021}
}
```

## Own label-checked meals (private)

- Packaged foods from my own food log where the whole pack was eaten, with the label not shown to the model.
- Kept in a folder outside the repository (`OWN_MEALS_DIR`). Not published: no photos, no entries, no dates. Only aggregate metrics appear in the README and `eval/results/`; per-meal rows stay in the git-ignored `per_plate.jsonl`.

## Test fixtures (synthetic)

- `eval/fixtures/` holds a synthetic mini Nutrition5k (made-up dish IDs and values, tiny images) and three synthetic own meals, so the eval pipeline can be tested offline. None of it is Nutrition5k data or a real meal.
- `tests/fixtures/` holds drawn images (shapes and printed text, no photos, no people) and hand-written model replies.

## Example photos

TODO(release: if an `examples/` folder is added, its photos are taken for this repository, with location and camera metadata stripped and checked with `tools/scrub.py`).
