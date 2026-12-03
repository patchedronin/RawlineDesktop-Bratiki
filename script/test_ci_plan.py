import unittest

from ci_plan import plan


class BuildPlanTests(unittest.TestCase):
    def test_windows_iteration_compiles_and_packages_only_its_platform(self):
        result = plan("windows-amd64", "1.2.2.3")
        self.assertEqual(result["test_oses"], ["windows-latest"])
        self.assertEqual(len(result["go_matrix"]["include"]), 1)
        self.assertEqual(result["cpp_matrix"]["include"][0]["dest_suffix"], "windows-amd64")
        self.assertEqual(result["pack_matrix"]["include"][0]["target"], "windows-amd64")

    def test_full_release_retains_all_platforms(self):
        result = plan("full", "1.2.2.4", publish="r")
        self.assertEqual(len(result["go_matrix"]["include"]), 9)
        self.assertEqual(len(result["cpp_matrix"]["include"]), 11)
        self.assertEqual(len(result["pack_matrix"]["include"]), 5)
        common = {row["cross_os"] + "-" + row["cross_arch"] for row in result["go_matrix"]["include"]}
        self.assertTrue(all(row["common"] in common for row in result["cpp_matrix"]["include"]))

    def test_partial_build_cannot_publish_or_supply_release_recovery(self):
        for kwargs in ({"publish": "r"}, {"publish": "p"}, {"common": "123"}, {"desktop": "123"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                plan("windows-amd64", "1.2.2.3", **kwargs)

    def test_bad_input_fails_before_any_compiler_is_queued(self):
        for kwargs in ({"version": "$(echo bad)"}, {"version": "1.2;exit"},
                       {"desktop": "123x"}, {"publish": "yes"}, {"scope": "other"}):
            args = {"scope": "full", "version": "1.2.2.3"} | kwargs
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                plan(**args)

    def test_incompatible_resume_modes_are_rejected(self):
        for kwargs in ({"desktop": "1", "common": "2"}, {"cpp": "1"},
                       {"pack": "1"}, {"common": "3", "cpp": "1", "pack": "2"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                plan("full", "1.2.2.3", **kwargs)

    def test_legacy_repair_modes_keep_their_limited_targets(self):
        self.assertEqual(len(plan("full", "1.2.2.3", common="1", cpp="2")["cpp_matrix"]["include"]), 1)
        self.assertEqual(len(plan("full", "1.2.2.3", common="1", pack="2")["pack_matrix"]["include"]), 2)


if __name__ == "__main__":
    unittest.main()
