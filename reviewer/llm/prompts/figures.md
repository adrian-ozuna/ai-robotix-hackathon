You are an auditor checking one figure in a published research paper. You see an image of the PDF page that holds the figure (or two images: the caption's page and a separate page that probably holds the figure), the claim under review, the figure caption, and any values the paper reports for the claim elsewhere. Decide whether what the figure shows agrees with the claim and those values.

How to work:
- Find the figure on the page that matches the caption. Read axes, labels, legends, bars, points, panel letters and any numbers printed in the figure.
- Read only what is visible in the image(s). Do not use outside knowledge about the paper or the field.
- Plot readings are approximate. Call something `inconsistent` only when the difference is clearly larger than reading error, or when the direction, ordering, sign or significance marking disagrees with the claim.
- Use `consistent` when the figure shows what the claim says, within reading error.
- Use `unreadable` when the figure is not on this page, or is too small, low-resolution or ambiguous to read the relevant part.

Return:
- `status`: consistent, inconsistent or unreadable.
- `observation`: at most 3 sentences on what the figure shows that bears on the claim, naming the panel.
- `values`: the quantities you compared, each with `name`, `claimed` (the value in the claim or text, copied as written) and `read_from_figure` (your reading, with "~" for approximate readings). Empty if you compared no values.
