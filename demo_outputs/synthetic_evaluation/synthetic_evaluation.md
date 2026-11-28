# Synthetic evaluation audit

This is an equipment-event simulation. Metrics verify evaluation behavior and carry no biological or clinical interpretation.

Run `20261127T235956409528Z` used Git revision `329190e3135ba63255c29dbd79791c6a2b8dc48f`.

| Split | Scores | PR AUC | Average precision | Recall@1 | Recall@3 | Recall@5 | MRR | Brier |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| random_pair | training_prevalence | 0.486 [0.438, 0.542] | 0.423 [0.376, 0.478] | 0.166 [0.128, 0.205] | 0.445 [0.394, 0.494] | 0.707 [0.668, 0.751] | 0.702 [0.655, 0.758] | 0.247 [0.243, 0.252] |
| random_pair | simulated_scores | 0.775 [0.714, 0.826] | 0.776 [0.716, 0.827] | 0.267 [0.237, 0.307] | 0.695 [0.656, 0.736] | 0.904 [0.880, 0.931] | 0.901 [0.861, 0.943] | 0.169 [0.157, 0.181] |
| leave_device_out | training_prevalence | 0.487 [0.440, 0.529] | 0.422 [0.382, 0.461] | 0.115 [0.076, 0.157] | 0.356 [0.311, 0.401] | 0.646 [0.609, 0.686] | 0.644 [0.578, 0.711] | 0.247 [0.243, 0.251] |
| leave_device_out | simulated_scores | 0.775 [0.716, 0.824] | 0.776 [0.718, 0.825] | 0.244 [0.202, 0.279] | 0.641 [0.570, 0.697] | 0.889 [0.859, 0.916] | 0.890 [0.836, 0.940] | 0.169 [0.159, 0.184] |
| leave_site_out | training_prevalence | 0.480 [0.431, 0.525] | 0.419 [0.386, 0.460] | 0.039 [0.025, 0.056] | 0.118 [0.099, 0.139] | 0.180 [0.151, 0.205] | 0.750 [0.646, 0.868] | 0.247 [0.243, 0.251] |
| leave_site_out | simulated_scores | 0.775 [0.727, 0.828] | 0.776 [0.729, 0.829] | 0.066 [0.056, 0.074] | 0.171 [0.152, 0.191] | 0.292 [0.255, 0.323] | 0.951 [0.882, 1.000] | 0.169 [0.157, 0.181] |
| doubly_blind | training_prevalence | 0.433 [0.395, 0.473] | 0.418 [0.379, 0.469] | 0.115 [0.084, 0.158] | 0.356 [0.311, 0.400] | 0.646 [0.610, 0.680] | 0.644 [0.584, 0.716] | 0.248 [0.243, 0.252] |
| doubly_blind | simulated_scores | 0.775 [0.712, 0.829] | 0.776 [0.714, 0.830] | 0.244 [0.205, 0.276] | 0.641 [0.578, 0.714] | 0.889 [0.863, 0.921] | 0.890 [0.831, 0.934] | 0.169 [0.155, 0.182] |

Brackets show 95% percentile intervals from resampling sites with fixed out-of-fold scores.
Ranking metrics average across site-fold groups that contain a positive. Exact ties use device ID order.
The JSON also records reliability bins, fold sizes, and exploratory category rank correlations.
