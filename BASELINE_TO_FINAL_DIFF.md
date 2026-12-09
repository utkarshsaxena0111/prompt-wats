# Baseline to final diff

Original archive SHA-256: d245893cbd6708e16a778478abea118e1b0264bf1fb8d399641a0ea24b0c8920

All original Python tests and protected FEFO/models/generator/risk, requirements, Render, frontend package files and version metadata verified byte identical. Docker startup only adds explicit proxy-header disable. Full unified text patch in `reports/final/baseline-to-final.patch`; binary generated-cache deletion represented by hash in manifest. Evidence and generated reports are not application code.

| Path | Status | Baseline SHA-256 | Candidate SHA-256 |
|---|---|---|---|
| `.github/workflows/ci.yml` | MODIFIED | `748f52bf42bf1611856507aa2f97529b183b5cbdea866270a66e98a2298b69a0` | `3706949335f11066e6147435ca242f80927e57979e7808dada6a17871ba4589a` |
| `.gitignore` | MODIFIED | `df9848aa32bbf83baf5fbd7edaf641fe822509f52151f80d7aae63490cbfc7f3` | `049331d33584d0b57a2f93155ab996d4effc21860faf1fe2790b1cd94fe1e8d5` |
| `CODE_QUALITY_REPORT.md` | ADDED | `` | `f735bd6e3d6d11179ec8e1995126758653e48aec8a96e6c347d92cd28d468163` |
| `Dockerfile` | MODIFIED | `5ef873701a263536624003334e2d7954b5ea5b1746e71fc06d8c903a6e6c05f5` | `cbb155092c82905a4e57d410d454a3d80f739806166d6abeaa7ac9a464072e62` |
| `FINAL_CHANGELOG.md` | ADDED | `` | `7248f266e995373cc7c3b845734a4733e25bb1f2811cc22afa57356b8841f06d` |
| `FINAL_TEST_REPORT.md` | ADDED | `` | `a189efd7c6499066fb7e78397b5c7d6860ac055ab5996c964dd7e0c42be1d569` |
| `PERFORMANCE_COMPARISON.md` | ADDED | `` | `7378e2f71d690629f002c5876861c38a84f045b1d73485834db8bb7d2bab826b` |
| `README.md` | MODIFIED | `774e9200e2863c8f7d40b3972e181e3b31d6d9264d7299cd0a041f16ab561380` | `3783434bd7254bfccc6c5c14e168a4375046c926cc898088155815b8e7411eb6` |
| `REMAINING_RISKS.md` | ADDED | `` | `258ab21da362eb4ad2072e86652b0395b15692a648f5f1916a64d9218c885868` |
| `SECURITY_AUDIT.md` | ADDED | `` | `55c5cba6c6c0d5dcdb249a4839120a4a4ae87a0b2cfe5f0ee27747dd57c7eb62` |
| `docs/DEPLOYMENT.md` | MODIFIED | `7a9273d8bc30caec26ff80278c444c1c5e2cf6ceedf0331a9f7e637976bdf23c` | `dbacb25d93ac7d9d747db836df57d6a8aa0f0d98038b46b5f7cde60e9b091457` |
| `scripts/benchmark_final.py` | ADDED | `` | `5ef5cfa70d569ebef4c658a2ae9650c1f7ad9cc6d7990689e1923c3c312285bb` |
| `scripts/compare_source_metrics.py` | ADDED | `` | `951c2df7fc64ad43ba7122e1d6526ea250004ced257ec49456cd4d620d78b17a` |
| `scripts/smoke_final.py` | ADDED | `` | `926e91db5b515f5f7f0f02217f88817a58fd26ad3403d927b41a69c7c8288f55` |
| `scripts/verify_astra_boundaries.py` | ADDED | `` | `3d006a0eb55342357b02f72d511530d3fe0466054c04e11ef6b9f2f502182f26` |
| `scripts/verify_forecast_calibration.py` | ADDED | `` | `7902805cb8b537afafb7af9f8612d4cfc2b5b7646049a773202d5fac3a329f1e` |
| `scripts/verify_large_models.py` | ADDED | `` | `d97f710ee93bb9ac3cc733eae9e0e9249e528ecf88d9c6208d3e51358b85c4f6` |
| `scripts/verify_optimizer_equivalence.py` | ADDED | `` | `36ea9498486578232ee29664a51b8f24df501a1f58df16ee23e400cde6934392` |
| `src/medsupply/api.py` | MODIFIED | `ce90ba98f48e8a88fe2beed3faad98149d9f0e73ac4afebe4b03d2775bbd808d` | `cd1f2bbff7b914f47e918e73d21534872cb1b0400739697ba9dfba0a87ad10fe` |
| `src/medsupply/domain.py` | MODIFIED | `c7fc2fcb4c1a12b35a801007b8d6a584910393e9d61b1cd57a840f153c359886` | `ce10c543c7b032691aaefbd283bc780eacf12fc5cd3d4f1b15110d36fe14a384` |
| `src/medsupply/forecasting.py` | MODIFIED | `92c290881316ca06e13dc17a93f9fb1bdc3ac76e31b7224136c0e6d748c60aaa` | `b59cc8c8e6c2927ec44fead8076e0f8a8e1e968d976b15fce54b73db2254f724` |
| `src/medsupply/multiperiod.py` | MODIFIED | `b3234761ad1ddc85a9b6905fed404d003d34c56bf1bbd9e0ab10d64a7fabb747` | `45e90feb9f4bd50fc0f2d5d57da34a9597a099e16525ffe95481c8dc3fb8d1a1` |
| `src/medsupply/planning.py` | MODIFIED | `5e3b7779f02cc2400295116b78ce9c0d051429c188cd78ec942331504acf8500` | `1c673100588132bcd3910c77b6ab208be3375934a508b79eea80cb4616d07aa1` |
| `src/medsupply/security.py` | ADDED | `` | `271a83b9af0e87757e0343e97bbe66bd13dcb4eae803663004a2cf152553d7b2` |
| `src/medsupply/service.py` | MODIFIED | `6ee12c58dd5e0003a6adaabf4be5e87045b35e0ff1fa3a926f959d0669a2992c` | `23bfccb1cf30406393768584a230ada2342faef65413c3d15a87b415b10c992d` |
| `src/medsupply/store.py` | ADDED | `` | `10fc8e8df71e1c10cd4d4aee1417eae1bd147a1ee5a580cbf1ac409c95fe4e7f` |
| `src/medsupply/validation.py` | ADDED | `` | `9f0e2901aa40a0c3f0941ce0a12122786df3da56ce7353a95f0467be3a8cacbf` |
| `tests/reference/__init__.py` | ADDED | `` | `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| `tests/reference/multiperiod_v761.py` | ADDED | `` | `b4e131b4d33b09c22347b46fb9d8d5b3319da842fe469f8e14af34ef50acc0f6` |
| `tests/reference/validate_plan_v761.py` | ADDED | `` | `6ee297a71b16990eee495e7e4c8a353d9d23525cd20dd87e187ea1a16a8fb18f` |
| `tests/test_astra_regressions.py` | ADDED | `` | `23e3cba2888960eb3fd8744ca86840d6c4dd7a9e9b4d01c7ce807cfa3125538f` |
| `tests/test_final_integration.py` | ADDED | `` | `cbd4a730acefc706b78e92c46ea82fac4c4b28669c9d78f16046553d522f4e4a` |
| `tests/test_multiperiod_equivalence.py` | ADDED | `` | `d0014894f6245e3011cc910ccd7e115ca8f5c3b65690e386a0d6950b1daee578` |
| `tests/test_store_and_ratelimit.py` | ADDED | `` | `85d275e91f21645d6fbb1b85ca79d34d0a4f63c5da3c4d2d4192796a673f406c` |
| `tests/test_validation_equivalence.py` | ADDED | `` | `e544f10c1b473b6cf8525dc66edb41a531d45c78274fabf38773580e711d0770` |
| `web/src/App.test.tsx` | MODIFIED | `bf0f1b7888f31f16be14ba9814e98ada749cd08e5d66e04568a087a8aa4ef9ca` | `9ab26e06e593f7322fd130dd9bf286995945969812c7a4a2be7fd8522d2be8f1` |
| `web/src/App.tsx` | MODIFIED | `dd471d25fb270013f6df8063ccc7a17a25d5be601f7efd9f957e60a783cea46d` | `85052dd163b2ac2700247fd8d6c28af4022b51babfddb078732b76a590ff3964` |
| `web/src/api.ts` | MODIFIED | `6bfc30dd2fe88b6a210747674cd38d2754f2ab353eb290989cb2ebccb5e1a0d3` | `809b1a05c0de20a557a2418c88d4a77842943f58ae4b5df03b5fe051730e5dfe` |
| `web/src/components/Assistant.tsx` | MODIFIED | `1ed618e446dc1f6a5e2a27cb4ba07fe63f34f42435ca2a473a3999707f0ebc16` | `00d5287ef6519e1f20d6f59136de30bc01f55051958cac1965af89583aa6f034` |
| `web/src/components/Tables.test.tsx` | ADDED | `` | `c6aa397233d53a89beab912ec10edbd9fe92b8de7d58a773361072ec6c962430` |
| `web/src/components/Tables.tsx` | MODIFIED | `8c198508d0a619ed4e4529e430c4df6c715b925d5caa1e658926f9222422265e` | `4f4b8b61cd9a1a9afb9cfacf85bbc4c4c59c73650ede6c441b46dc87bb1c6461` |
| `web/src/components/WhatIfPanel.tsx` | MODIFIED | `a1c61a1785aba8475f6e0e8ce3391911748d849030e5281ccb4725e3ab564ed6` | `cdbc8db31943f0a1c01b63cb4b00a789ebcdd82306e23265a870561741f6b3b6` |
| `web/src/hooks.ts` | ADDED | `` | `950314ea3966d77a685eaa5c6ce68d3accadae23e324f7015bc6da16a7536a0b` |
| `web/src/style.css` | MODIFIED | `6a6f74f6e6103743c4c5b14c7144edfb1ea6df2528ba6675ab4373ee7474968e` | `42764557cc26caad07430f907dcbc22307cc3f92728f8b451c20cb42695943fb` |
| `web/src/types.ts` | MODIFIED | `f18f4f57374b8d7aa78e06ee9a3233c37ec9d90f49ca4b36c708addab526e3e6` | `60705ec79b282e22b7144fb7bdfe5bc1561f73d5e221e60e278f5062e5a51ff7` |
| `web/tsconfig.tsbuildinfo` | DELETED | `a01929ebf3aa208656e9fbb46385a77d3966758674dd3b9ab52c1c83efd38f6b` | `` |
