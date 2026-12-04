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

project_dir=${SLURM_SUBMIT_DIR:-$(cd "$(dirname "$0")" && pwd)}
cd "$project_dir"

module load conda
conda activate /blue/pinaki.sarder/j.fermin/conda/envs/tissue_seg

python TRIDENT/run_batch_of_slides.py \
  --task seg \
  --wsi_dir "$1" \
  --job_dir "$2" \
  --search_nested \
  --segmenter "${SEGMENTER:-hest}" \
  --gpus 0
