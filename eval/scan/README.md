# Scan evaluation answers

`labels.csv` holds the right answers for the real photos used to measure the box, prescription and shelf
scans (format and procedure: `docs/SCAN_EVALUATION.md`). The photos themselves stay on the machine that
measures, in folders that git ignores (`data/test-pictures/`, `data/eval/images/`), because they can show
people and most of those from news sites are copyrighted. `source_url` says where each one was found.

`result-*.json` are the results of a run: numbers, failure cases and the confidence table, never a picture
or the text that was read.

Never write a patient's, a doctor's or anyone's name, phone or id in these files. A prescription is cut to
its medicine lines before it is saved or sent to a model.
