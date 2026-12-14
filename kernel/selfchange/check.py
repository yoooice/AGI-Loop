import pathlib, sys
v = pathlib.Path(__file__).with_name('sandbox.py').read_text(encoding='utf-8')
sys.exit(0 if 'value = 2' in v else 1)
