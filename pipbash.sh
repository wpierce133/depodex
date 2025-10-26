#!/usr/bin/env bash

# Exit immediately if a command exits with a non-zero status
set -e

# Function to check if a command exists
command_exists () {
    command -v "$1" >/dev/null 2>&1
}

# 1. Install wget and other essential system dependencies if not already installed
echo "Checking for wget and essential system packages..."
if ! command_exists wget ; then
    echo "Installing wget and essential system packages..."
    sudo apt-get update -y
    sudo apt-get install -y wget
fi

# Install necessary system packages
echo "Installing necessary system packages..."
sudo apt-get update -y
sudo apt-get install -y
sudo apt-get install -y texlive-xetex texlive-fonts-recommended texlive-plain-generic -y
sudo apt-get install fonts-dejavu fonts-liberation -y
sudo apt-get install texlive-luatex -y
sudo apt-get install tesseract-ocr -y \
    pandoc \
    build-essential \
    python3.11 \
    python3.11-venv \
    python3.11-dev

# 2. Ensure Python 3.11 is installed
if ! command_exists python3.11 ; then
    echo "Python 3.11 not found. Installing Python 3.11..."
    sudo apt-get update -y
    sudo apt-get install -y python3.11 python3.11-venv python3.11-dev
fi
    

# 4. Check if Python 3.11 is installed, else install it
if ! command_exists python3.11 ; then
    echo "Python 3.11 not found. Installing Python 3.11..."
    sudo apt-get install -y python3.11 python3.11-venv python3.11-dev
fi

# 5. Create a pip-based virtual environment outside Google Drive directory
VENV_DIR="$HOME/envs/ddexsync-env"

# Ensure the parent directory exists
mkdir -p "$HOME/envs"

# Remove any existing incomplete virtual environment
if [ -d "$VENV_DIR" ]; then
    echo "Removing existing virtual environment directory '$VENV_DIR'..."
    rm -rf "$VENV_DIR"
fi

echo "Creating virtual environment '$VENV_DIR' with Python 3.11 using --copies..."
python3.11 -m venv --copies "$VENV_DIR"
echo "Virtual environment '$VENV_DIR' created."

# 6. Activate the virtual environment
echo "Activating virtual environment..."
source "$VENV_DIR/bin/activate"

# 7. Upgrade pip to the latest version
echo "Upgrading pip..."
pip install --upgrade pip

# 8. Navigate to your project directory
PROJECT_DIR="/home/wpierce/SimpleDDEX_backup"
echo "Navigating to project directory '$PROJECT_DIR'..."
cd "$PROJECT_DIR"

# 9. Install Python dependencies in editable mode
echo "Installing Python dependencies in editable mode..."
pip install --editable .

# 10. Install any additional pip packages if necessary
echo "Installing additional pip packages..."
pip install pypandoc

# 11. Download Enhanced English Tesseract training data
echo "Downloading Enhanced English Tesseract training data..."
wget https://github.com/tesseract-ocr/tessdata_best/raw/main/eng.traineddata -O eng.traineddata

# 12. Move the training data to the Tesseract data directory
echo "Configuring Tesseract data directory..."
mkdir -p ~/.local/share/tessdata
mv eng.traineddata ~/.local/share/tessdata/

# 13. Set and persist TESSDATA_PREFIX
echo "Setting TESSDATA_PREFIX environment variable..."
export TESSDATA_PREFIX=~/.local/share/
if ! grep -q "TESSDATA_PREFIX" ~/.bashrc; then
    echo 'export TESSDATA_PREFIX=~/.local/share/' >> ~/.bashrc
    echo "Added TESSDATA_PREFIX to ~/.bashrc"
fi

# Source bashrc to ensure changes take effect in current session
source ~/.bashrc

# 14. Download necessary NLTK data
echo "Downloading NLTK data..."
python -m nltk.downloader punkt words averaged_perceptron_tagger maxent_ne_chunker stopwords

# 15. Final message
echo "Setup complete. The virtual environment '$VENV_DIR' is ready with all packages and enhanced English training data."
echo "To activate the environment in future sessions, run: source $VENV_DIR/bin/activate"