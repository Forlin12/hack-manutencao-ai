"""Renderizador cirúrgico em 300 DPI para recortes do esquema EPLAN (14-01E422737.pdf).

Usa coordenadas top-left do PyMuPDF (bbox já normalizado na ingestão) para gerar
recortes nítidos com destaque visual do componente ou referência cruzada.
"""

from pathlib import Path
from typing import Optional, Tuple
import pymupdf
from PIL import Image, ImageDraw

from src.config import EPLAN_MASTER_PDF, CROPS_DIR


def render_eplan_crop(
    pdf_page: int,
    bbox: Tuple[float, float, float, float],
    output_path: Optional[Path] = None,
    padding_pt: float = 220.0,
    dpi: int = 300,
    highlight_color: Tuple[int, int, int] = (220, 38, 38),
    pdf_path: Path = EPLAN_MASTER_PDF,
) -> Path:
    """Renderiza um recorte 300 DPI em torno de `bbox` (x0, y0, x1, y1 em pt, origem top-left).

    Args:
        pdf_page: Número da página PDF (base 1).
        bbox: Retângulo alvo (x0, y0, x1, y1) no sistema de coordenadas do PyMuPDF.
        output_path: Caminho do PNG de saída (se None, salva em CROPS_DIR).
        padding_pt: Margem de contexto em pontos PDF ao redor do alvo.
        dpi: Resolução de renderização (padrão 300 DPI).
        highlight_color: Cor RGB da borda de destaque no componente.
        pdf_path: Caminho do PDF EPLAN mestre.

    Returns:
        Path do arquivo PNG salvo.
    """
    CROPS_DIR.mkdir(parents=True, exist_ok=True)
    if output_path is None:
        output_path = CROPS_DIR / f"eplan_p{pdf_page}_{int(bbox[0])}_{int(bbox[1])}.png"

    x0, y0, x1, y1 = bbox
    with pymupdf.open(pdf_path) as doc:
        if pdf_page < 1 or pdf_page > len(doc):
            raise ValueError(f"Página PDF fora do intervalo (1..{len(doc)}): {pdf_page}")
        page = doc[pdf_page - 1]
        page_rect = page.rect

        # Garante área mínima legível para símbolos/textos pequenos
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        half_w = max((x1 - x0) / 2.0 + padding_pt, 280.0)
        half_h = max((y1 - y0) / 2.0 + padding_pt, 210.0)

        clip = pymupdf.Rect(
            max(page_rect.x0, cx - half_w),
            max(page_rect.y0, cy - half_h),
            min(page_rect.x1, cx + half_w),
            min(page_rect.y1, cy + half_h),
        )

        scale = dpi / 72.0
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

        # Desenha retângulo de destaque preciso sobre o bbox alvo dentro do recorte
        draw = ImageDraw.Draw(img)
        rx0 = max(0, int((x0 - clip.x0) * scale) - 4)
        ry0 = max(0, int((y0 - clip.y0) * scale) - 4)
        rx1 = min(img.width - 1, int((x1 - clip.x0) * scale) + 4)
        ry1 = min(img.height - 1, int((y1 - clip.y0) * scale) + 4)
        for offset in range(4):
            draw.rectangle(
                [rx0 - offset, ry0 - offset, rx1 + offset, ry1 + offset],
                outline=highlight_color,
            )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(output_path, format="PNG", optimize=True)
    return output_path


def render_eplan_full_page(
    pdf_page: int,
    bbox: Optional[Tuple[float, float, float, float]] = None,
    output_path: Optional[Path] = None,
    dpi: int = 180,
    highlight_color: Tuple[int, int, int] = (220, 38, 38),
    pdf_path: Path = EPLAN_MASTER_PDF,
) -> Path:
    """Renderiza a folha EPLAN inteira (com cabeçalho, colunas e cadeia completa), destacando `bbox` se fornecido."""
    CROPS_DIR.mkdir(parents=True, exist_ok=True)
    if output_path is None:
        output_path = CROPS_DIR / f"full_p{pdf_page}.png"

    with pymupdf.open(pdf_path) as doc:
        if pdf_page < 1 or pdf_page > len(doc):
            raise ValueError(f"Página PDF fora do intervalo (1..{len(doc)}): {pdf_page}")
        page = doc[pdf_page - 1]
        scale = dpi / 72.0
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

        if bbox is not None:
            x0, y0, x1, y1 = bbox
            draw = ImageDraw.Draw(img)
            rx0 = max(0, int(x0 * scale) - 6)
            ry0 = max(0, int(y0 * scale) - 6)
            rx1 = min(img.width - 1, int(x1 * scale) + 6)
            ry1 = min(img.height - 1, int(y1 * scale) + 6)
            for offset in range(4):
                draw.rectangle(
                    [rx0 - offset, ry0 - offset, rx1 + offset, ry1 + offset],
                    outline=highlight_color,
                )

        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(output_path, format="PNG", optimize=True)
    return output_path
