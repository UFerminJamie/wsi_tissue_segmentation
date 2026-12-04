#!/usr/bin/env bash
#SBATCH --account=sarder-hubmap
#SBATCH --qos=sarder-hubmap
#SBATCH --job-name=tissue_segmentation
#SBATCH --output=logs/tissue_segmentation_%j.out
#SBATCH --error=logs/tissue_segmentation_%j.err
#SBATCH --time=12:00:00
#SBATCH --mem=32G
#SBATCH --cpus-per-task=8
#SBATCH --partition=hpg-turin
#SBATCH --gres=gpu:l4:1

set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "Usage: sbatch run_batch_slide.sh WSI_DIR JOB_DIR" >&2
  exit 2
fi

project_dir=${SLURM_SUBMIT_DIR:-$(cd "$(dirname "$0")" && pwd)}
cd "$project_dir"
wsi_dir=$1
job_dir=$2
trident_dir=${TRIDENT_DIR:-"$project_dir/TRIDENT"}
trident_env=${TRIDENT_CONDA_ENV:-tissue_seg}
segmenter=${SEGMENTER:-hest}

if [[ ! -d "$wsi_dir" ]]; then
  echo "WSI directory not found: $wsi_dir" >&2
  exit 2
fi
if [[ ! -f "$trident_dir/run_batch_of_slides.py" ]]; then
  echo "TRIDENT runner not found: $trident_dir/run_batch_of_slides.py" >&2
  exit 2
fi

module load conda
conda activate "$trident_env"

python "$trident_dir/run_batch_of_slides.py" \
  --task seg \
  --wsi_dir "$wsi_dir" \
  --job_dir "$job_dir" \
  --search_nested \
  --segmenter "$segmenter" \
  --gpus 0
