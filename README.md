# lbn-archive
La bola negra — Creative Research Archive

## [《黑球》访谈与报道 · Interviews](interviews/README.md)

精校访谈、相关报道及《紫外线》首发访谈的 HTML 图文版。

## RSS V2

The five published categories keep their original feed URLs, channel metadata, and historical items. [LBN · Pending Review](https://yoshiki412997.github.io/lbn-archive/pending-review.xml) is also listed in the site's OPML and can be added individually to Reeder Classic.

### Enable in GitHub

1. Apply the V2 changes to `main`. In **Settings → Pages → Build and deployment**, set **Source** to **GitHub Actions**. Keep the Pages environment available to deployments from `main`.
2. The repository owner can review immediately. To authorize other maintainers who can label Issues, set the repository Actions variable `LBN_AUTHORIZED_REVIEWERS` to their GitHub logins, separated by commas or spaces.
3. In **Actions → LBN archive and Pages**, run the workflow on `main`. Leave discovery unchecked for the first deployment, or check it to search immediately. The scheduler searches at 00:23 and 12:23 UTC (08:23 and 20:23 China Standard Time). Scheduled runs may be delayed by GitHub.
4. Check the Pages deployment job, then open the [archive index](https://yoshiki412997.github.io/lbn-archive/) and [pending RSS](https://yoshiki412997.github.io/lbn-archive/pending-review.xml). Verify the pending feed's title and that the existing five feed links still return RSS.

### Review

Open the candidate from Reeder or [GitHub Issues](https://github.com/yoshiki412997/lbn-archive/issues?q=is%3Aissue+is%3Aopen+label%3A%22lbn+pending+review%22). Read the original source. Apply exactly one decision label.

| Label | Effect |
| --- | --- |
| `approved` | Publishes to the suggested category. Apply a single `category: …` label before approval if a different category is needed. |
| `rejected` | Records the exclusion and prevents future requeueing of the same article. |
| `duplicate` | Records the duplicate and prevents future requeueing. You can add a public link to the earlier article in an Issue comment for reference. |
| No decision label | Keeps the article in the pending feed. |

Only label events attributable to the owner or an authorized reviewer can make a decision. If an unauthorized user applied a decision label, remove it and apply it again from an authorized account. Remove conflicting labels before approving. Decisions are recorded once and the workflow closes completed Issues. Comments and edits are not commands. Use Issues for public source metadata only. Keep private notes and unpublished drafts outside GitHub.

### Discovery and maintenance

Targeted Bing News RSS queries and selected publisher feeds seed discovery. A trusted publisher feed or trusted publisher page metadata must verify the title and publication date before automatic publication. An interview or behind-the-scenes headline, the film title, and a named contributor with a matching craft signal are required. Relevant uncertain leads go to review, with up to eight new candidates per search. Routine news and publicity are excluded. Canonical URLs, tracking-free identities, and matching substantial headlines identify repeats. Reviewers can mark translations and syndication that lack a common URL or headline as duplicates.

`archive/records.json` preserves discovery identities and review status. Publication only adds items to the existing XML. The workflow pushes its review records before creating Issues, recovers bot-created Issues after interrupted runs, and deploys a Pages artifact directly. The artifact contains the index, RSS, and OPML. A failed run can be rerun from Actions with the current state on `main`. If branch protection blocks the workflow's archive commits, permit this workflow to update `main` before enabling discovery.

Run fixtures with `python3 -m unittest discover -s tests -v`, render locally with `python3 -m archive render`, and preview public discovery without writing to GitHub with `python3 -m archive preview`.
