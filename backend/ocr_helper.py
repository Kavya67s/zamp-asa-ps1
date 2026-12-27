import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import urllib.error


def run_local_ocr(png_bytes: bytes) -> tuple[str, str]:
    """
    Cross-platform local OCR:
    - On Windows: uses built-in WinRT Windows.Media.Ocr.OcrEngine.
    - On Linux/macOS (e.g. Docker/Render/Railway): uses tesseract CLI if installed.
    Returns (ocr_text, engine_name).
    """
    if sys.platform != "win32":
        if not shutil.which("tesseract"):
            return "", ""
        tmp_png = None
        work_dir = os.path.join(os.path.dirname(__file__), "data")
        os.makedirs(work_dir, exist_ok=True)
        try:
            with tempfile.NamedTemporaryFile(suffix=".png", dir=work_dir, delete=False) as f_png:
                f_png.write(png_bytes)
                tmp_png = f_png.name
            proc = subprocess.run(
                ["tesseract", tmp_png, "stdout", "--psm", "6"],
                capture_output=True,
                text=True,
                timeout=20,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip(), "Tesseract OCR"
            return "", ""
        except Exception:
            return "", ""
        finally:
            if tmp_png and os.path.exists(tmp_png):
                try:
                    os.remove(tmp_png)
                except OSError:
                    pass

    return run_windows_ocr(png_bytes), "Windows.Media.Ocr"


def run_windows_ocr(png_bytes: bytes) -> str:
    """
    Uses Windows built-in WinRT Windows.Media.Ocr.OcrEngine via PowerShell
    to perform real OCR on rasterized scanned PDF pages with zero external dependencies.
    """
    tmp_png = None
    tmp_ps1 = None
    work_dir = os.path.join(os.path.dirname(__file__), "data")
    os.makedirs(work_dir, exist_ok=True)
    try:
        with tempfile.NamedTemporaryFile(suffix=".png", dir=work_dir, delete=False) as f_png:
            f_png.write(png_bytes)
            tmp_png = f_png.name

        ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapPixelFormat, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapAlphaMode, Windows.Graphics.Imaging, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime]

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}})[0]

function Await($WinRtTask, $ResultType) {{
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}}

$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{tmp_png}')) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
if ($bitmap.BitmapPixelFormat -ne [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8) {{
    $bitmap = [Windows.Graphics.Imaging.SoftwareBitmap]::Convert($bitmap, [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8, [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied)
}}
$lang = New-Object Windows.Globalization.Language('en-US')
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
$lines = $result.Lines | ForEach-Object {{ $_.Text }}
$lines -join "`n"
"""
        with tempfile.NamedTemporaryFile(suffix=".ps1", mode="w", encoding="utf-8", dir=work_dir, delete=False) as f_ps1:
            f_ps1.write(ps_script)
            tmp_ps1 = f_ps1.name

        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", tmp_ps1],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
        return ""
    except Exception:
        return ""
    finally:
        for p in (tmp_png, tmp_ps1):
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass


def call_gemini_extract(
    raw_text: str,
    png_bytes: bytes | None,
    api_key: str,
) -> dict | None:
    """
    Calls Gemini 2.5 Flash to extract structured invoice fields from either raw PDF text
    or a rendered PNG image (for scanned PDFs). Returns parsed JSON dict or None on error.
    """
    if not api_key:
        return None

    prompt = (
        "You are an Accounts Payable invoice extraction engine. Extract the following fields from this invoice "
        "and return ONLY valid JSON (no markdown fences):\n"
        "{\n"
        '  "vendor_name": string or null,\n'
        '  "vendor_tax_id": string or null,\n'
        '  "invoice_number": string or null,\n'
        '  "invoice_date": string or null,\n'
        '  "due_date": string or null,\n'
        '  "po_reference": string or null,\n'
        '  "currency": string or "USD",\n'
        '  "line_items": [{"description": string, "qty": number, "unit_price": number, "amount": number}],\n'
        '  "subtotal": number or null,\n'
        '  "tax_amount": number or null,\n'
        '  "adjustments": number (shipping and fees positive, discounts negative, else 0),\n'
        '  "tax_mode": "separated" | "embedded" | "none",\n'
        '  "total_amount": number or null\n'
        "}\n"
        "If a field says [MISSING] or is absent, return null for that field."
    )

    parts = [{"text": prompt}]
    if raw_text and len(raw_text.strip()) > 30:
        parts.append({"text": f"INVOICE TEXT:\n{raw_text}"})
    elif png_bytes:
        parts.append({
            "inline_data": {
                "mime_type": "image/png",
                "data": base64.b64encode(png_bytes).decode("utf-8"),
            }
        })
    else:
        return None

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    payload = json.dumps({
        "contents": [{"parts": parts}],
        "generationConfig": {"temperature": 0.0, "responseMimeType": "application/json"},
    }).encode("utf-8")

    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json", "x-goog-api-key": api_key}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            text = body["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text)
    except Exception:
        return None
