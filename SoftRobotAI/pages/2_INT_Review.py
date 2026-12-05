from pathlib import Path
import sys

website=Path(__file__).resolve().parents[2]/'website'
sys.path.insert(0,str(website))
from int_review_app import render
render()
