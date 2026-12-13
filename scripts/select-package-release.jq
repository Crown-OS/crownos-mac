# Ties on the publication timestamp use tag name for stable selection.
map(select((.isDraft == false) and (.publishedAt != null) and (.tagName | startswith("packages-"))))
| sort_by([.publishedAt, .tagName])
| last
| .tagName // empty
