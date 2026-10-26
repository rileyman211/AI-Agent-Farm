# Existing promo-copy offer review packet

`service_offer_packets/local_promo_copy` holds the existing seven-file draft,
fictional sample and owner-review instructions. The offline builder packages
these current bytes with a generated manifest. It does not contact a model,
publish an offer, configure checkout, or grant approval.

From a reviewed source checkout, choose a new absolute directory outside source:

```powershell
python -m tools.build_service_offer_review --output-dir F:\ULTRON-Offer-Review
python -m tools.build_service_offer_review --output-dir F:\ULTRON-Offer-Review --verify-only
```

The first command refuses existing destinations. The second reads the existing
packet without replacing its files. These examples do not establish that the PC
has this revision or that a packet has been built there.

Verification compares all files and the closed `REVIEW_PACKET.zip` with current
source and the proposed offer terms. It requires exactly the seven outputs,
review README and generated manifest. ZIP members must represent ordinary files:
Unix links/directories/special file types, DOS directory/volume flags, encrypted
entries and altered original names are refused. Extra fields are refused because
the owned builder emits none, and extraction tools can interpret them as an
alternate filename. Stored and deflated compression are the supported profile.
The local and central headers must agree on the exact filename, codec, flags,
CRC and sizes; local extra fields and streaming data descriptors are outside
this seekable builder's profile. Central-directory checks alone cannot prove
what another extractor will read from a local header.
Each member is read within its expected source size and compared byte for byte.
Verification does not extract the archive or repair a rejected packet.

The ordinary Windows/Unix file metadata emitted by the builder remains accepted.
A failure preserves the existing packet for inspection. A passing report proves
mechanical package integrity; all commercial gates remain false. Source-backed
usefulness, owner scope/public-copy approval, approved distribution, checkout,
observed payment and verified customer delivery require separate evidence.
