#!/usr/bin/env python3
import importlib.util
import pathlib
import unittest


PIPELINE_PATH = pathlib.Path(__file__).with_name("pipeline.py")


def load_pipeline_module():
    spec = importlib.util.spec_from_file_location("cashtrack_pipeline", PIPELINE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class PipelineSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pipeline = load_pipeline_module()

    def test_contact_confidence_prefers_email_and_linkedin(self):
        candidate = {
            "email_raw": "owner@example.com",
            "decisor_linkedin_url": "https://linkedin.com/in/jane-doe",
            "decisor_nome_raw": "Jane Doe",
            "decisor_cargo_raw": "proprietário/sócio",
            "website_maps": "https://example.com",
            "website_classificacao": "site_oficial",
            "segmento": "clínica estética",
            "reviews": 120,
            "telefone": "(11) 99999-9999",
        }
        conf = self.pipeline._contact_confidence(candidate)
        self.assertGreaterEqual(conf["identity_conf"], 0.8)
        self.assertGreaterEqual(conf["role_conf"], 0.8)
        self.assertGreaterEqual(conf["reachability_conf"], 0.8)
        self.assertGreaterEqual(conf["overall_conf"], 0.8)

    def test_select_strong_candidates_returns_exact_target(self):
        # Three strong + one weak to ensure thresholding/order works.
        strong = []
        for i in range(3):
            c = {
                "nome_estabelecimento": f"Empresa Forte {i+1}",
                "cidade": "São Paulo",
                "email_raw": "owner@example.com",
                "decisor_linkedin_url": f"https://linkedin.com/in/forte-{i+1}",
                "decisor_nome_raw": "Pessoa Forte",
                "decisor_cargo_raw": "proprietário/sócio",
                "website_maps": "https://empresa.com",
                "website_classificacao": "site_oficial",
                "segmento": "serviços",
                "reviews": 100 + i,
                "telefone": "(11) 99999-9999",
            }
            c.update(self.pipeline._contact_confidence(c))
            strong.append(c)

        weak = {
            "nome_estabelecimento": "Empresa Fraca",
            "cidade": "São Paulo",
            "email_raw": "não encontrado",
            "decisor_linkedin_url": "",
            "decisor_nome_raw": "não encontrado",
            "decisor_cargo_raw": "não encontrado",
            "website_maps": "não encontrado",
            "website_classificacao": "não_encontrado",
            "segmento": "serviços",
            "reviews": 0,
            "telefone": "(11) 99999-9999",
        }
        weak.update(self.pipeline._contact_confidence(weak))

        pack = self.pipeline.select_strong_candidates(strong + [weak], strong_n=3, backup_n=5)
        self.assertEqual(pack["selection_stats"]["a_tier_count"], 3)
        self.assertEqual(len(pack["top_strong_candidates"]), 3)
        names = [c["nome_estabelecimento"] for c in pack["top_strong_candidates"]]
        self.assertNotIn("Empresa Fraca", names)
        self.assertGreaterEqual(len(pack["backup_candidates"]), 1)

    def test_select_strong_candidates_ranking_order(self):
        # Build candidates with descending overall confidence and verify order is preserved.
        candidates = []
        for i, overall in enumerate([0.92, 0.81, 0.74, 0.60], start=1):
            c = {
                "nome_estabelecimento": f"Empresa {i}",
                "cidade": "Curitiba",
                "identity_conf": 0.9 if i <= 3 else 0.5,
                "role_conf": 0.9 if i <= 3 else 0.4,
                "reachability_conf": 0.9 if i <= 3 else 0.3,
                "business_fit_conf": 0.8 if i <= 3 else 0.4,
                "overall_conf": overall,
                "reviews": 100 - i,
            }
            candidates.append(c)

        pack = self.pipeline.select_strong_candidates(candidates, strong_n=3, backup_n=5)
        top_names = [c["nome_estabelecimento"] for c in pack["top_strong_candidates"]]
        self.assertEqual(top_names, ["Empresa 1", "Empresa 2", "Empresa 3"])


class DecisorNameValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pipeline = load_pipeline_module()

    def test_real_person_name_accepts_brazilian_full_names(self):
        for name in [
            "Maria de Fátima",
            "João Silva",
            "Ana Paula Souza",
            "José Carlos Levenhagen",
        ]:
            self.assertTrue(
                self.pipeline._is_real_person_name(name, ""),
                f"expected real-person True for {name!r}",
            )

    def test_real_person_name_rejects_phrasal_junk(self):
        junk = [
            "deste estabelecimento",
            "ou responsável legal de",
            "Eles são",
            "atualmente como",
            "partir do nome do",
            "fundador da rede Coco",
            "proprietário da clínica veterinária",
            "Lavajato Almeida",  # first token is establishment-like
            "Técnico Médico",
        ]
        for name in junk:
            self.assertFalse(
                self.pipeline._is_real_person_name(name, "STOPCAR LAVAJATO"),
                f"expected real-person False for {name!r}",
            )

    def test_real_person_name_rejects_establishment_first_token(self):
        # First token "Coco" appears in "Coco Bambu" — must reject.
        self.assertFalse(
            self.pipeline._is_real_person_name("Coco Bambu Owner", "Coco Bambu"),
        )

    def test_linkedin_slug_extracts_real_person(self):
        cases = [
            ("https://www.linkedin.com/in/julianahaussler/", "Coco Bambu", ""),
            # "julianahaussler" is one token after split, fails 2-words rule → ''
            ("https://br.linkedin.com/in/maria-de-fatima-83610725a",
             "Acarajé da Nice Floripa", "Maria De Fatima"),
            ("https://www.linkedin.com/in/jose-carlos-levenhagen-de-mello-neto-babb0897",
             "Odonto Clean", "Jose Carlos Levenhagen De Mello Neto"),
        ]
        for url, est, expected in cases:
            got = self.pipeline._name_from_linkedin_slug(url, est)
            self.assertEqual(got, expected, f"url={url}")

    def test_linkedin_slug_rejects_company_like_slugs(self):
        for url, est in [
            # establishment-overlapping slugs
            ("https://www.linkedin.com/in/barbearia-savassi/", "Barbearia Belo Horizonte"),
            ("https://br.linkedin.com/in/instituto-fisiatrico-de-goias-78a1a9110",
             "Instituto Fisiátrico de Goiás"),
            ("https://br.linkedin.com/in/lava-jato-el-shaday-46641766", "L.R Lava-Jato"),
            # business-indicator tokens in slug
            ("https://br.linkedin.com/in/mega-clive-pet-shop-2b4011306", "Pet Shop Central"),
            ("https://br.linkedin.com/in/aqua-dental-urgencia-emergencia-odontologica",
             "Emergência 24h"),
            ("https://br.linkedin.com/in/crianca-feliz-infantil", "Escola Feliz"),
            # company endpoints — must return ''
            ("https://www.linkedin.com/company/cashtrack/", "Cashtrack"),
            # garbage
            ("", "Anywhere"),
            ("not a url", "Anywhere"),
        ]:
            self.assertEqual(
                self.pipeline._name_from_linkedin_slug(url, est), "",
                f"expected '' for url={url!r}",
            )

    def test_real_person_name_rejects_business_tokens_anywhere(self):
        # Mid- or end-position business tokens must also disqualify.
        for name in [
            "Mega Clive Pet Shop",
            "Aqua Dental Urgência Emergência Odontológica",
            "Criança Feliz",
            "João Silva Veterinário",
            "Competence Contabilidade",
            "Bonita Consultoria Empresarial",
            "Tech Celulares Reparos",
        ]:
            self.assertFalse(
                self.pipeline._is_real_person_name(name, ""),
                f"expected False for {name!r}",
            )


if __name__ == "__main__":
    unittest.main()
