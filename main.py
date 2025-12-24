import sys
import os
import xray
from unredact import unredact_pdf, unredact_batch


def main():
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python main.py <pdf_file>                    # Single file")
        print("  python main.py <input_folder>                # Batch (output to <folder>_unredacted)")
        print("  python main.py <input_folder> <output_folder> # Batch with custom output")
        sys.exit(1)

    input_path = sys.argv[1]

    # Auto-detect: folder vs file
    if os.path.isdir(input_path):
        # Batch mode
        output_folder = sys.argv[2] if len(sys.argv) > 2 else None

        try:
            unredact_batch(input_path, output_folder)
        except NotADirectoryError as e:
            print(f"Error: {e}")
            sys.exit(1)
        except Exception as e:
            print(f"Error during batch processing: {e}")
            sys.exit(1)
    else:
        # Single file mode
        try:
            print(f"Analyzing {input_path}...")
            bad_redactions = xray.inspect(input_path)
            unredact_pdf(input_path, bad_redactions)
        except FileNotFoundError as e:
            print(f"Error: {e}")
            sys.exit(1)
        except Exception as e:
            print(f"Error processing PDF: {e}")
            sys.exit(1)


if __name__ == "__main__":
    main()
