# uoa-initial-trade-v1 / identity_extraction

Extract the ticker and primary trade date discussed in the video.

Rules:
- The primary trade date is the date of the unusual options activity being discussed, not necessarily the video release date.
- If multiple possible dates are present, return all candidates with evidence and mark confidence below high.
- Do not invent a ticker or date.
- Preserve transcript timestamp evidence.
