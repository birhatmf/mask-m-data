from pathlib import Path
import plistlib
import tempfile
import unittest

from mask_data.desktop import build_parser, valid_input_files


class DesktopEntryTests(unittest.TestCase):
    def test_filter_mode_accepts_multiple_documents_and_output_directory(self):
        args = build_parser().parse_args(
            ["--filter", "--output-dir", "/tmp/results", "one.pdf", "two.xlsx"]
        )

        self.assertTrue(args.filter)
        self.assertEqual(args.output_dir, Path("/tmp/results"))
        self.assertEqual(args.files, [Path("one.pdf"), Path("two.xlsx")])

    def test_context_filter_mode_is_headless(self):
        args = build_parser().parse_args(["--context-filter", "one.pdf", "two.pdf"])

        self.assertTrue(args.context_filter)
        self.assertEqual(args.files, [Path("one.pdf"), Path("two.pdf")])

    def test_only_existing_supported_files_are_kept(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pdf = root / "report.pdf"
            pdf.write_bytes(b"%PDF")
            text = root / "notes.txt"
            text.write_text("not supported")

            self.assertEqual(valid_input_files([pdf, text, root / "missing.pdf"]), [pdf.resolve()])

    def test_macos_quick_action_uses_automator_file_input_and_pdf_menu_filter(self):
        contents = (
            Path(__file__).parents[1]
            / "integrations"
            / "macos"
            / "Mask Data ile Filtrele.workflow"
            / "Contents"
        )
        with (contents / "document.wflow").open("rb") as stream:
            workflow = plistlib.load(stream)
        with (contents / "Info.plist").open("rb") as stream:
            info = plistlib.load(stream)

        self.assertEqual(
            workflow["workflowMetaData"]["serviceInputTypeIdentifier"],
            "com.apple.Automator.fileSystemObject",
        )
        self.assertEqual(info["NSServices"][0]["NSSendFileTypes"], ["com.adobe.pdf"])


if __name__ == "__main__":
    unittest.main()
