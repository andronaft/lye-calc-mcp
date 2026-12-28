"""Control values from the Lye Calc app's own tests (test/calc_test.dart) and published recipes, through the MCP
client the way ChatGPT or Claude would call the tools.  Run: python -m unittest discover tests"""
import asyncio
import unittest

from lye_calc_mcp import core as s


def call(tool, args):
    from mcp import Client

    from lye_calc_mcp import server

    async def run():
        async with Client(server.server) as client:
            return await client.call_tool(tool, args)

    r = asyncio.run(run())
    return (not r.is_error, r.structured_content if not r.is_error else r.content[0].text)


class Core(unittest.TestCase):
    def test_olive_1000g(self):
        # SoapCalc: olive 0.190 KOH, 1000 g at 5 % superfat → 128.6 g NaOH.
        r = s.calculate(s.Recipe(oils=[("olive", 1000)]))
        self.assertAlmostEqual(r.naoh_g, 128.6, delta=0.1)
        self.assertEqual(r.koh_g, 0)

    def test_qualities_olive(self):
        q = s.calculate(s.Recipe(oils=[("olive", 1000)])).qualities
        for k, v in {"hardness": 17, "cleansing": 0, "conditioning": 82, "creamy": 17, "iodine": 85, "ins": 105}.items():
            self.assertAlmostEqual(q[k], v, places=6, msg=k)

    def test_names_in_other_languages(self):
        self.assertEqual(s.resolve("Оливкова олія").id, "olive")
        self.assertEqual(s.resolve("huile d'olive").id, "olive")
        self.assertIn("coconut76", [o.id for o in s.find_oils("kokos")])

    def test_mold(self):
        # 10 × 3.5 × 3 in = 105 in³ × 0.4 = 42 oz.
        self.assertAlmostEqual(s.mold_oil_grams(10, 3.5, 3, inches=True), 42 * 28.349523125, places=6)


class Tools(unittest.TestCase):
    def test_palm_free_recipe(self):
        # The Soapery: 180 olive, 144 coconut, 90 shea, 36 castor at 5 % → 63 g NaOH, 135 g water, 13.5 g EO.
        ok, r = call("calculate_soap_recipe", {
            "oils": [{"oil": "olive", "amount": 180}, {"oil": "coconut76", "amount": 144},
                     {"oil": "shea", "amount": 90}, {"oil": "castor", "amount": 36}],
            "water_mode": "percent_of_oils", "water_percent_of_oils": 30})
        self.assertTrue(ok, r)
        self.assertEqual(r["oils_total"], 450)
        self.assertAlmostEqual(r["naoh"], 63, delta=1)
        self.assertAlmostEqual(r["water"], 135, delta=0.01)
        self.assertAlmostEqual(r["fragrance"], 13.5, delta=0.01)
        self.assertIn("utm_source=mcp", r["more"]["google_play"])

    def test_liquid_soap_koh(self):
        # Alliance Chemical: 200 coconut, 200 olive, 100 castor, 3 % superfat → 115.8 g of 90 % KOH, water 3:1.
        ok, r = call("calculate_soap_recipe", {
            "oils": [{"oil": "coconut76", "amount": 200}, {"oil": "olive", "amount": 200},
                     {"oil": "castor", "amount": 100}],
            "lye_type": "koh", "superfat_percent": 3, "water_mode": "ratio", "water_to_lye_ratio": 3})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["koh"], 115.8, delta=0.05)
        self.assertAlmostEqual(r["water"], 347, delta=0.5)
        self.assertEqual(r["naoh"], 0)

    def test_percent_and_ounces(self):
        ok, r = call("calculate_soap_recipe", {
            "oils": [{"oil": "Olive oil", "amount": 70}, {"oil": "coconut76", "amount": 30}],
            "oils_in_percent": True, "total_oil_weight": 32, "unit": "oz"})
        self.assertTrue(ok, r)
        grams = s.calculate(s.Recipe(oils=[("olive", 70), ("coconut76", 30)], by_percent=True,
                                     total_oils_g=32 * s.GRAMS_PER["oz"])).naoh_g
        self.assertAlmostEqual(r["naoh"], grams / s.GRAMS_PER["oz"], places=2)

    def test_kilograms_and_pounds_keep_the_lye_exact(self):
        # 350 g of olive oil at 5 % superfat needs 45.04 g of NaOH: "0.05 kg" would be lye heavy (superfat −5.5 %).
        for unit in ("kg", "lb"):
            for oils in (0.1, 0.25, 0.35, 0.5, 1, 2):
                ok, r = call("calculate_soap_recipe", {"oils": [{"oil": "olive", "amount": oils}], "unit": unit})
                self.assertTrue(ok, r)
                self.assertAlmostEqual(r["naoh"] / (oils * 0.95 * s.OILS["olive"].sap_naoh), 1, delta=0.005)
                self.assertAlmostEqual(r["water"] / r["naoh"], 67 / 33, delta=0.02)
        ok, r = call("size_soap_batch", {"mold_length": 3, "mold_width": 3, "fill_height": 2, "unit": "kg"})
        self.assertAlmostEqual(r["oil_weight"], 3 * 3 * 2 * 0.4 * 0.028349523125, places=4)

    def test_lookup_folds_the_table_once(self):
        # 30 oils by name in one call must not fold the whole table again for each of them.
        calls = []
        fold = s.fold
        s.fold = lambda text: calls.append(text) or fold(text)
        try:
            ok, r = call("size_soap_batch", {"target_batch_weight": 1000,
                                             "oils_percent": [{"oil": "Olive oil", "amount": 100 / 30}] * 30})
        finally:
            s.fold = fold
        self.assertTrue(ok, r)
        self.assertLess(len(calls), 200)

    def test_percent_not_100_blocks(self):
        ok, r = call("calculate_soap_recipe", {
            "oils": [{"oil": "olive", "amount": 70}, {"oil": "coconut76", "amount": 20}], "oils_in_percent": True})
        self.assertTrue(ok, r)
        self.assertTrue(r["blocked"])
        self.assertEqual(r["naoh"], 0)

    def test_unknown_oil_warns(self):
        ok, r = call("calculate_soap_recipe", {"oils": [{"oil": "olive", "amount": 500},
                                                        {"oil": "unicorn fat", "amount": 100}]})
        self.assertTrue(ok, r)
        self.assertTrue(any("unicorn fat" in w for w in r["warnings"]))

    def test_find_oil(self):
        ok, r = call("find_soap_oil", {"query": "shea"})
        self.assertTrue(ok, r)
        self.assertEqual(r["oils"][0]["id"], "shea")

    def test_batch_weight(self):
        ok, r = call("size_soap_batch", {"target_batch_weight": 1000, "oils_percent": [
            {"oil": "olive", "amount": 70}, {"oil": "coconut76", "amount": 30}]})
        self.assertTrue(ok, r)
        res = s.calculate(s.Recipe(oils=[("olive", 70), ("coconut76", 30)], by_percent=True,
                                   total_oils_g=r["oil_weight"]))
        self.assertAlmostEqual(res.batch_g, 1000, delta=0.5)

    def test_limits(self):
        for args in ({"oils": []}, {"oils": [{"oil": "olive", "amount": float("inf")}]},
                     {"oils": [{"oil": "olive", "amount": 1e12}]},
                     {"oils": [{"oil": "olive", "amount": 100}], "superfat_percent": 150}):
            ok, _ = call("calculate_soap_recipe", args)
            self.assertFalse(ok, args)
        ok, msg = call("size_soap_batch", {})
        self.assertFalse(ok)
        self.assertIn("mold_length", msg)  # the reason reaches the model, not just "Error executing tool"


if __name__ == "__main__":
    unittest.main()
