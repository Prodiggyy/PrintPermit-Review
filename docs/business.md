# Would a shop pay for one job?

[Back to the README](../README.md) · [Open the example order](https://printpermit-production.up.railway.app/review/helix-desk-cup?copies=3)

A shop has an order for three cups. It has never sold this design before and may never sell it again. The designer already offers a monthly license. Would both sides do better by charging for just those three copies?

For the shop, that depends on how often the design sells. For the designer, it depends on how much work it takes to collect a small payment and issue a license.

## Where a per-copy price makes sense

We looked at [SellThatPrint](https://sellthatprint.com/) on December 16, 2026. Of 90 listed designers, 75 had an open commercial offer with a visible monthly entry price. We counted one price per designer. The median was **US$10.20**. Different plans cover different catalogs, attribution rules and selling rights.

A [seller discussion](https://www.reddit.com/r/3Dprinting/comments/1is25pb/continuing_to_prosper_in_3d_printing/) describes paying subscriptions while printing only a few designs. In a [designer discussion](https://forum.bambulab.com/t/licensing-your-designs-for-commercial-use/105454), a creator describes the work of collecting small international payments. Both are useful leads for interviews. Neither tells us what a shop would pay for PrintPermit.

Consider a hypothetical $1.50 designer royalty plus a $0.25 service fee per copy. Three copies cost the shop **$5.25**. At six copies, the total reaches **$10.50**, and a comparable $10.20 subscription would cost less. A shop that regularly prints several designs by the same creator may be better served by a catalog membership such as [Slimprint’s](https://thangs.com/designer/Slimprint/memberships). A designer could lower the cap to keep repeat orders competitive.

## What is left after printing three cups?

The [slicing report](../static/trial.json) measures the original cup in the recorded trial. The smaller test cup included here has different material and print time requirements. PrusaSlicer estimated 73.81 g of filament and just under six hours per cup. We did not print a physical sample. The other figures below are assumptions in US dollars. The demo charges test CKB and collects no platform fee.

| Item | Calculation | Amount |
| --- | --- | ---: |
| Retail sales | 3 cups at $24 | $72.00 |
| Filament | 221.43 g at $22/kg | −$4.87 |
| Machine time | About 18 hours at $1.20/hour | −$21.60 |
| Labor and packing | 3 at $4 | −$12.00 |
| Designer royalty | 3 at $1.50 | −$4.50 |
| Service fee | 3 at $0.25 | −$0.75 |
| **Shop contribution** | **Before overhead, failed prints, shipping, selling fees and tax** | **$28.28** |

Open [job-economics.html](job-economics.html) in a browser from a local copy. Change the retail price to $14. The same job now loses about $1.72 before those additional costs.

## The first commercial test

Start with a designer who already receives requests to sell physical copies. Give the designer a link to include in the next five replies. The shop keeps its own customer and retail checkout. Record how many shops open a quote, complete payment and return for another order. Ask anyone who stops whether price, funding a wallet or confidence in the license was the issue.

The numbers leave little room for manual support. At $0.75 per three-copy job, ten designers with five jobs each generate just $37.50 a month in service fees. Each job buys 135 seconds of support at $20 an hour before infrastructure costs. A repeat order that needs no email or staff time is the outcome to look for.

We have tested the software with sample accounts. Demand, willingness to pay and operating costs remain open questions.
