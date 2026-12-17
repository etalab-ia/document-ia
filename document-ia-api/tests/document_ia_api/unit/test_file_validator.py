import io
from unittest.mock import MagicMock

from document_ia_api.core.file_validator import FileValidator


class TestFileValidation:
    """Test cases for file validation logic."""

    def test_validate_pdf_file(self):
        """Test PDF file validation."""

        # Create a proper mock file object
        mock_file = MagicMock()
        mock_file.filename = "test.pdf"
        mock_file.content_type = "application/pdf"

        # Mock the file-like object properly
        mock_file_obj = MagicMock()
        mock_file_obj.read.return_value = (
            b"%PDF-1.4\n1 0 obj\n<<\n/Type /Catalog\n/Pages 2 0 R\n>>\nendobj\n"
        )
        mock_file_obj.tell.side_effect = [
            0,
            1024,
        ]  # First call returns 0, second returns file size
        mock_file_obj.seek = MagicMock()
        mock_file.file = mock_file_obj

        is_valid, error, mime_type = FileValidator.validate_file(mock_file)
        assert is_valid
        assert error is None
        assert mime_type == "application/pdf"
        mock_file_obj.read.assert_called_once_with(FileValidator.MAGIC_READ_BYTES)
        assert mock_file_obj.seek.call_args_list[-1].args == (0,)

    def test_validate_png_file(self):
        """Test PNG file validation."""

        # Create a proper mock file object
        mock_file = MagicMock()
        mock_file.filename = "test.png"
        mock_file.content_type = "image/png"

        # Mock the file-like object properly
        mock_file_obj = MagicMock()
        mock_file_obj.read.return_value = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00\x00\x04\x00\x01\xf6\x178\xea\x00\x00\x00\x00IEND\xaeB`\x82"
        mock_file_obj.tell.side_effect = [
            0,
            1024,
        ]  # First call returns 0, second returns file size
        mock_file_obj.seek = MagicMock()
        mock_file.file = mock_file_obj

        is_valid, error, mime_type = FileValidator.validate_file(mock_file)
        assert is_valid
        assert error is None
        assert mime_type == "image/png"
        mock_file_obj.read.assert_called_once_with(FileValidator.MAGIC_READ_BYTES)
        assert mock_file_obj.seek.call_args_list[-1].args == (0,)

    def test_validate_unsupported_file_type(self):
        """Test unsupported file type validation."""

        # Create a proper mock file object
        mock_file = MagicMock()
        mock_file.filename = "test.txt"
        mock_file.content_type = "text/plain"

        # Mock the file-like object properly
        mock_file_obj = MagicMock()
        mock_file_obj.read.return_value = b"This is a text file"
        mock_file_obj.tell.side_effect = [
            0,
            1024,
        ]  # First call returns 0, second returns file size
        mock_file_obj.seek = MagicMock()
        mock_file.file = mock_file_obj

        is_valid, error, mime_type = FileValidator.validate_file(mock_file)
        assert not is_valid
        assert error is not None
        assert "not supported" in error

    def test_validate_file_reads_at_most_magic_header_and_resets_cursor(self):
        """Ensure validate_file reads at most MAGIC_READ_BYTES (8192) and resets pointer to 0."""
        pdf_header = b"%PDF-1.4\n1 0 obj\n<<\n/Type /Catalog\n>>\nendobj\n"
        large_payload = pdf_header + (b"0" * (2 * 1024 * 1024))  # ~2 MiB
        raw_stream = io.BytesIO(large_payload)

        read_sizes: list[int | None] = []
        original_read = raw_stream.read

        def tracking_read(size: int | None = -1) -> bytes:
            read_sizes.append(size)
            return original_read(size)

        raw_stream.read = tracking_read  # type: ignore[method-assign]

        mock_file = MagicMock()
        mock_file.filename = "large.pdf"
        mock_file.content_type = "application/pdf"
        mock_file.file = raw_stream

        is_valid, error, mime_type = FileValidator.validate_file(mock_file)

        assert is_valid is True
        assert error is None
        assert mime_type == "application/pdf"
        assert FileValidator.MAGIC_READ_BYTES == 8192
        assert read_sizes == [8192]
        assert raw_stream.tell() == 0

    def test_validate_file_resets_cursor_even_when_read_fails(self):
        """Ensure file cursor is reset to 0 in finally block even if read raises."""
        mock_file = MagicMock()
        mock_file.filename = "broken.pdf"
        mock_file.content_type = "application/pdf"

        mock_file_obj = MagicMock()
        mock_file_obj.tell.side_effect = [0, 1024]
        mock_file_obj.read.side_effect = OSError("disk read error")
        mock_file_obj.seek = MagicMock()
        mock_file.file = mock_file_obj

        is_valid, error, mime_type = FileValidator.validate_file(mock_file)

        assert is_valid is False
        assert error is not None
        assert mime_type is None
        mock_file_obj.read.assert_called_once_with(FileValidator.MAGIC_READ_BYTES)
        assert mock_file_obj.seek.call_args_list[-1].args == (0,)
