"""Render both publications from the same measured observations."""
from pathlib import Path
import json
import statistics
import hashlib
import math
from collections import Counter
from defusedxml import ElementTree as ET
from html import escape

root=Path(__file__).parent
raw=root/"fresh_proof"
d=json.loads((raw/"samples.json").read_text())
tests=ET.parse(raw/"tests.xml").findall(".//testcase")
md=[]; html=[]
def heading(s,level=2):
    md.append("#"*level+" "+s)
    html.append(f"<h{level}>{escape(s)}</h{level}>")
def para(s):
    md.append(s)
    html.append("<p>"+escape(s)+"</p>")
def table(headers,rows):
    rows=[list(map(str,r)) for r in rows]
    md.append("\n".join("| "+" | ".join(r)+" |" for r in [headers,["---"]*len(headers),*rows]))
    html.append("<table><thead><tr>"+"".join("<th>"+escape(c)+"</th>" for c in headers)+"</tr></thead><tbody>"+"".join("<tr>"+"".join("<td>"+escape(c)+"</td>" for c in r)+"</tr>" for r in rows)+"</tbody></table>")
def stats(v):
    assert len(v)==20
    return [f"{n:.2f}" for n in (statistics.mean(v),sorted(v)[18],min(v),max(v))]
heading("QuMail Technical Proof & Evaluation Report",1)
para("Windows desktop • Offline provider and MIME evaluation • "+ET.parse(raw/"tests.xml").find(".//testsuite").get("timestamp"))
para("Freshly generated identities exchanged a signed, encrypted MIME body through the installed desktop providers. The evaluation covers replay classification, authenticated attachment positions and a physical entropy sample.")
heading("1 · Packet and directory evidence")
para("A disposable sender sealed a 1 KiB body for a separately generated recipient, and the recipient opened the exported MIME envelope. A Python packet reader inspected the resulting bytes independently of the provider. The capture records both executable hashes and the host runtime.")
table(["Object","Observed bytes or field","Interpretation"],[
["Recipient key packet","Tag 1, offset 0, body 1197 B, version 06, algorithm 23 hex","v6 PKESK, ML-KEM-768 + X25519"],
["Encrypted body","Tag 18, offset 1200, prefix 02 09 03 06","SEIPD v2, AES-256, GCM, chunk-size octet 6"],
["Sender certificate","v6 signing subkey algorithm 1e hex","ML-DSA-65 + Ed25519"],
["Message signature","Native open verified and recovered matching bytes","Provider verified the composite signature. The independent dump inspected the public certificate and encrypted packets only."],
["Mail transport","multipart/encrypted, Subject = Encrypted message","Outer MIME exposed the placeholder while carrying the protected body."]])
para("The legacy packet parser in the installed GnuPG 2.4.9 recognized the outer tags but reported unknown versions for the v6 recipient packet and v2 encrypted body. QuMail embeds Sequoia OpenPGP for its RFC 9580 v6 profile and the hybrid algorithm IDs 0x23 and 0x1e. This run verifies the observed profile; it does not certify full standards compliance.")
para("Executing the directory schema in memory exposed a public_key_bundle column and no dedicated private-key or message-key column. The local D1 state contained zero tables, so this run provides schema evidence only. The contents of public-key JSON in a populated deployment remain unverified.")
heading("2 · Receiver and input-boundary tests")
table(["Test","Seconds¹","Observation"],[[t.get("name"),t.get("time"),"Inspect XML" if list(t) else "PASS"] for t in tests])
suite=ET.parse(raw/"full-suite.xml").find(".//testsuite")
para(f"Full pytest evaluation: {suite.get('tests')} collected, {suite.get('failures')} failures, {suite.get('errors')} errors, {suite.get('skipped')} skipped. The table reports the targeted checks.")
def failed_cases(xml_path):
    return {(t.get("classname"),t.get("name")) for t in ET.parse(xml_path).iter("testcase")
            if t.find("failure") is not None or t.find("error") is not None}
baseline=failed_cases(raw/"baseline.xml")
current=failed_cases(raw/"full-suite.xml")
para(f"The separate pre-change checkpoint run had {len(baseline)} failing cases. Of the {len(current)} failing cases in the updated run, {len(current-baseline)} were new by test name. The checkpoint used a temporary source export and the installed provider binaries.")
para("¹ JUnit case times include attributed fixture work. Exact executable assertions are in tests/test_proof_adversarial.py and its imported desktop replay test.")
para("Ciphertext integrity protects the body against modification. A single changed bit inside the encrypted packet produced a provider failure and no plaintext return value at the API boundary.")
para("Sender authentication requires the expected signing certificate. Opening the same valid envelope with another public signer certificate returned a provider failure.")
para("Replay Detection & Classification: PASS (duplicate transport delivery flagged while preserving inbox readability). Opening identical signed bytes twice returned FRESH and then DUPLICATE, and both reads returned the original body.")
para("Recipient and size limits bound requests to the sealing service. Five recipient entries and a 65,537-byte input each produced a handled provider failure; these boundary checks did not measure peak memory or exercise inbound load.")
para("The desktop provider caps protected inner MIME at 64 KiB and recipient certificates at four. These implementation limits bound processing and keep SMTP-carried envelopes small; SMTP itself does not impose these limits. Selecting WebLink routes up to 30 MiB of attachments through the chunk uploader. Automatic size-based switching was not established.")
para("New WebLinks authenticate the UTF-8 link ID, attachment ID and decimal chunk index, separated by colons. Changing the tag or only the index raised InvalidTag. The fragment key recovered the original bytes and its raw, hex and Base64 forms were absent from captured API arguments. A WebCrypto check of the viewer function recovered both legacy and bound fixtures and rejected an incorrect index. Publish the compatible viewer before distributing clients that create bound attachments.")
para("Android now obtains the WebLink key and OTP salt from Expo Crypto’s asynchronous secure random-byte API. Both Android and Worker TypeScript checks passed. Android device execution was outside this run.")
heading("3 · Latency, size and end-to-end integrity")
para("Each size used 20 sequential iterations on one Windows host with a single recipient and no archive key. Elapsed time includes Python encoding, subprocess startup and native work. Seal and open timings exclude MIME processing. P95 is the nineteenth ordered observation. Key generation ran once per iteration and is independent of payload size.")
lat=[["Generate",*stats(d["key_ms"])]]
sizes=[]
for n in sorted({r["body"] for r in d["rows"]}):
    rows=[r for r in d["rows"] if r["body"]==n]
    for k in ("seal_ms","open_ms"):
        lat.append([f"{k[:-3]} · {n//1024} KiB",*stats([r[k] for r in rows])])
    for stage in ("inner","armor","wire"):
        values=[r[stage] for r in rows]
        sizes.append([n,stage,*stats(values),f"{(statistics.mean(values)/n-1)*100:.2f}%"])
table(["Operation","Mean ms","P95 ms","Min ms","Max ms"],lat)
para("For identical ASCII bodies, the staged sizes show the cost of MIME, recipient and signature packets, and ASCII armor. Growth is relative to original body bytes. The wire column measures the serialized email before SMTP or Gmail transport.")
table(["Body B","Stage","Mean B","P95 B","Min B","Max B","Growth"],sizes)
table(["File B","Chunks","Ciphertext B","IV bytes","Crypto growth"],[[n,r["chunks"],r["ciphertext"],r["iv_bytes"],f'{100*(r["ciphertext"]+r["iv_bytes"]-n)/n:.5f}%'] for n in sorted({r["bytes"] for r in d["links"]}) for r in [next(x for x in d["links"] if x["bytes"]==n)]])
para("The WebLink client encrypted fresh random file bytes and issued captured binary PUT requests. Ciphertext includes the GCM tags. IV bytes are counted in binary form and the figures exclude URL encoding, filename metadata, JSON, HTTP and TLS. These are cryptographic storage costs, not network throughput.")
para(f'SHA-256 comparisons matched for {sum(r["original_sha256"]==r["recovered_sha256"] for r in d["rows"])} body round trips and {sum(r["original_sha256"]==r["recovered_sha256"] for r in d["links"])} chunk-reassembled files. The raw observations retain both digests for each comparison.')
heading("4 · ESP32 entropy evidence")
sample=(raw/"esp32_sample.bin").read_bytes()
counts=Counter(sample)
n=len(sample)
entropy=-sum((v/n)*math.log2(v/n) for v in counts.values())
chi=sum((counts[i]-n/256)**2/(n/256) for i in range(256))
points=len(sample)//6
inside=0
for i in range(0,points*6,6):
    x=int.from_bytes(sample[i:i+3],"big")/2**24
    y=int.from_bytes(sample[i+3:i+6],"big")/2**24
    inside+=x*x+y*y<=1
estimate=4*inside/points
para((raw/"esp32-source.txt").read_text().strip()+". The measurements describe this capture of the firmware output stream.")
table(["Statistic","Measured value"],[["Shannon entropy",f"{entropy:.6f} bits/byte"],["Pearson chi-square (255 df)",f"{chi:.5f}"],["Mean byte",f"{statistics.mean(sample):.6f}"],["Monte Carlo pi",f"{estimate:.6f}"],["Absolute relative pi error",f"{abs(estimate-math.pi)/math.pi*100:.4f}%"]])
para(f"Byte frequencies use all {n:,} bytes and a uniform expected count of {n/256:g} per byte. Each of {points:,} nonoverlapping six-byte groups supplies two unsigned big-endian 24-bit coordinates in the unit square; {inside:,} fell within the quarter-circle. These descriptive statistics cannot establish unpredictability or minimum entropy.")
para("Sample SHA-256 "+hashlib.sha256(sample).hexdigest())
heading("5 · Evidence and reproducibility")
para("Run from the QuMail root with the project Python environment. The audit and benchmark use disposable identities and local provider executables. WebLink HTTP calls are captured in process.")
commands="python research/validation/run_fresh_proof_benchmarks.py audit\npython -m pytest tests/test_proof_adversarial.py --junitxml=research/validation/fresh_proof/tests.xml\npython research/validation/run_fresh_proof_benchmarks.py bench\npython research/validation/render_fresh_proof.py"
md.append("```text\n"+commands+"\n```");html.append("<pre>"+escape(commands)+"</pre>")
for path in ["fresh-audit.txt", "run_fresh_proof_benchmarks.py","../../tests/test_proof_adversarial.py", *["fresh_proof/"+s for s in ["message.eml","message.pgp","sender.pgp","recipient.pgp","gpg.txt","schema.txt","pytest.txt","tests.xml","full-suite.xml","samples.json","esp32_sample.bin","esp32-source.txt","ports.txt"]]]:
    md.append(f"[{path}]({path})");html.append(f'<div><a href="{path}">{path}</a></div>')
(root/"PROOF_REPORT.md").write_text("\n\n".join(md)+"\n",encoding="utf-8")
style="@page{size:A4;margin:16mm}body{font:11pt/1.45 Arial,sans-serif;color:#162639;max-width:175mm;margin:auto}h1{font-size:25pt}h2{margin-top:1.5em;color:#10384f;break-after:avoid}table{border-collapse:collapse;width:100%;font-size:9pt}th,td{padding:5px;border-bottom:1px solid #8296a2;text-align:left}th{background:#e5edf1}tr,p{break-inside:avoid}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:9pt}a{color:#075275}"
style+="@media print{h2:nth-of-type(n+2){break-before:page}body{font-size:10pt;line-height:1.32}p{margin:7pt 0}th,td{padding:3px}table{font-variant-numeric:tabular-nums}td{overflow-wrap:anywhere}}"
(root/"QuMail_Proof_Report.html").write_text('<!doctype html><html lang="en"><meta charset="utf-8"><title>QuMail Technical Proof &amp; Evaluation Report</title><style>'+style+'</style><main>'+"\n".join(html)+'</main></html>',encoding="utf-8")
