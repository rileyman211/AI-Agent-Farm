import importlib
import unittest


class PhotoRendererFontFallbackTests(unittest.TestCase):
    def test_photo_renderer_imports_with_available_or_builtin_fonts(self):
        mod = importlib.import_module('engine.photo_renderer')
        self.assertIn(mod._MEDIA_REGULAR, {'MediaSans', 'Helvetica'})
        self.assertIn(mod._MEDIA_BOLD, {'MediaSansBold', 'Helvetica-Bold'})


if __name__ == '__main__':
    unittest.main()
