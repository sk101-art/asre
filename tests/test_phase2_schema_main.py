import unittest
from unittest.mock import patch, MagicMock
from pathlib import Path
import json

from phase2.schema import main

class SchemaMainTests(unittest.TestCase):
    @patch("phase2.schema.argparse.ArgumentParser.parse_args")
    @patch("phase2.schema.Path.write_text")
    @patch("phase2.schema.Path.replace")
    @patch("phase2.schema.Path.mkdir")
    @patch("builtins.print")
    def test_schema_main(self, mock_print, mock_mkdir, mock_replace, mock_write, mock_args):
        args = MagicMock()
        args.output_dir = "dummy_dir"
        mock_args.return_value = args
        
        main()
        
        # Check that 3 schemas were written
        self.assertEqual(mock_write.call_count, 3)
        self.assertEqual(mock_print.call_count, 3)
