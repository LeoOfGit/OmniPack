# OmniPack Compilation Guide

This guide will walk you through the process of building the **OmniPack** executable from source.

## 1. Prerequisites

Before you begin, ensure your system has the following software installed:

### Required Tools
- **Python 3.10+**: Latest stable version recommended.
- **C Compiler**: Nuitka requires a C compiler to generate binary files.
    - **Windows**: Visual Studio with the "Desktop development with C++" workload is recommended. The build script detects supported Visual Studio installations, including Visual Studio Insiders, and falls back to Zig when MSVC is unavailable.
    - **macOS**: Install Xcode or run `xcode-select --install`.
    - **Linux**: Install `gcc` or `clang`.

### Recommended Tools
- **uv**: An extremely fast Python package and project manager. If `uv` is found in your system PATH, the build script will automatically bundle it into the generated program.
    - Install command: `powershell -c "irm https://astral.sh/uv/install.ps1 | iex"` (Windows)

## 2. Install Dependencies

The project uses Nuitka for compilation and depends on several specific libraries.

1. **Create and Activate a Virtual Environment (Optional but recommended)**:
   ```bash
   python -m venv .venv
   # Windows
   .\.venv\Scripts\activate
   # macOS/Linux
   source .venv/bin/activate
   ```

2. **Install Runtime Dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

3. **Install Build Tools**:
   The build script `build_app.py` will automatically check for and install the following dependencies:
   - `nuitka`: The core compiler.
   - `zstandard`: Used to speed up the Nuitka compilation process.
   - `Pillow`: Used for icon conversion.

## 3. Start Compilation

OmniPack provides an automated build script `build_app.py`. It handles icon conversion, resource bundling, and OS-specific configurations.

Run the following in the project root:

```bash
python build_app.py
```

The default build reuses Nuitka caches and does not remove the existing `dist` directory. To start from a clean build output, run:

```bash
python build_app.py --clean
```

### Main script execution flow:
1. **Environment Check**: Imports the required build packages and attempts to install them with pip if any are missing.
3. **Icon Handling**: 
   - Automatically searches for `resources/OmniPack.png`.
   - Uses the existing `.ico` on Windows, or creates one from the PNG if needed.
   - Uses an existing `.icns` on macOS, or falls back to the PNG.
4. **Resource Bundling**: Packages non-Python resources from `resources`, `docs`, and `ui`, plus the `uv` executable when it is available on `PATH`.
5. **Nuitka Compilation**: Generates a standalone executable using `--onefile` mode.

## 4. Build Output

Once compilation is complete, you can find the generated files in the `dist` directory:

- **Windows**: `dist/OmniPack.exe`
- **macOS**: `dist/OmniPack.app`
- **Linux**: `dist/OmniPack`

## 5. FAQ

### Q: Why is `uv` not found?
**A**: The script will warn you if `uv` is missing. If you want OmniPack to manage environments efficiently, ensure `uv` is in your system PATH. The program will still run without it, but some features may be limited.

### Q: Why is compilation so slow?
**A**: Nuitka's `--onefile` compilation involves significant C code generation and linking, typically taking several minutes. Installing `zstandard` can speed up the bundling process.

### Q: Anti-virus false positives?
**A**: Nuitka-generated standalone programs are sometimes flagged by Windows Defender. It's recommended to temporarily disable real-time protection or add the `dist` directory as an exclusion during compilation.

### Q: How to enable admin privileges?
**A**: On Windows, the build script defaults to using `--windows-uac-admin`. The generated `.exe` will automatically request administrator rights when launched.
