"""Cross-check the archived input data against a downloaded PDF and TNTP trips."""
import argparse
import csv
import hashlib
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent


def check(pdf, trips):
    assert hashlib.sha256(pdf.read_bytes()).hexdigest() == "dd565b816006cad4fb6dcb1e9e6fda9d0dc84479c1f4f2adfd76cfecda16ce2d"
    assert hashlib.sha256(trips.read_bytes()).hexdigest() == "56f9566857f3f66730fd5c4232258d7ee3ac2931a476526331afd062f4958de7"
    text = subprocess.check_output(["pdftotext","-layout",str(pdf),"-"],text=True)
    appendix = text.split("Table A1. OD travel demand of Sioux Falls network.")[1]
    published = {}
    for line in appendix.splitlines():
        if re.fullmatch(r"(?:\s*\d+\s+){11}\d+\s*",line):
            cells = list(map(int,line.split()))
            for origin,dest,amount in zip(cells[::3],cells[1::3],cells[2::3]):
                assert (origin,dest) not in published
                published[origin,dest] = amount
    with (HERE / "inputs/table_a1.csv").open() as f:
        archive = {(int(r["origin"]),int(r["destination"])):int(r["demand"]) for r in csv.DictReader(f)}
    assert archive == published and len(archive) == 528 and sum(archive.values()) == 360600
    tntp = {}
    for block in re.split(r"Origin\s+",trips.read_text())[1:]:
        origin,body = block.split("\n",1)
        for dest,amount in re.findall(r"(\d+)\s*:\s*([\d.]+)",body):
            if float(amount) > 0:
                tntp[int(origin),int(dest)] = float(amount)
    assert {(d,o):v for (o,d),v in tntp.items()} == archive
    print("Verified 528 published OD entries;",sum(tntp[k]!=v for k,v in archive.items()),"differ from TNTP direction.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf", type=Path)
    parser.add_argument("trips", type=Path)
    args = parser.parse_args()
    check(args.pdf,args.trips)
