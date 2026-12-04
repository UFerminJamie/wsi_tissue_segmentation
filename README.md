# Tissue Segmentation

This codebase uses TRIDENT to segment tissue in nested whole-slide image directories, then summarizes the resulting contours as tissue area and biopsy counts in an Excel workbook.

## Installation

From the project directory, clone TRIDENT if it is not already present, then create the `tissue_seg` Conda environment:

```bash
if [[ ! -d TRIDENT ]]; then
  git clone https://github.com/mahmoodlab/trident.git TRIDENT
fi
cd TRIDENT
module load conda
conda create -n tissue_seg python=3.10 pip -y
conda activate tissue_seg
python -m pip install -e .
python -m pip install openpyxl
cd ..
```

## Run segmentation

Set the WSI and output directories:

```bash
WSI_DIR=/path/to/wsis
JOB_DIR=/path/to/segmentation_output
mkdir -p logs
sbatch run_batch_slide.sh "$WSI_DIR" "$JOB_DIR"
```

`run_batch_slide.sh` requests one L4 GPU on HiPerGator and runs TRIDENT with `--task seg --search_nested`. It writes contour GeoJSON files to `$JOB_DIR/contours_geojson`. HEST is the default segmenter and requires its model weights; set `SEGMENTER=otsu` for Otsu segmentation.

## Calculate Tissue Area

After segmentation finishes:

```bash
python scripts/tissue_segmentation/calculate_tissue_area.py "$WSI_DIR" "$JOB_DIR"
```

The output is `$JOB_DIR/tissue_area_summary.xlsx`. The `slide_summary` sheet has one row per SVS file and these columns:

- `svs_file`
- `total_tissue_area_px2`
- `total_tissue_area_um2`
- `tissue_biopsy_count`
- `tissue_areas_um2_by_biopsy` (JSON list, one area per retained contour)

The `filtering` sheet records the dataset-derived small-contour threshold and the number of contours removed. MPP metadata from each slide is used for µm²; pass `--mpp VALUE` when slides lack MPP metadata. Existing workbooks are not overwritten unless `--overwrite` is supplied.
