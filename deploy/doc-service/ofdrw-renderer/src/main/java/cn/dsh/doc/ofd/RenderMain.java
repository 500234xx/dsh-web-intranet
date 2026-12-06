package cn.dsh.doc.ofd;

import org.ofdrw.converter.FontLoader;
import org.ofdrw.converter.ImageMaker;
import org.ofdrw.core.basicType.ST_Box;
import org.ofdrw.reader.ContentExtractor;
import org.ofdrw.reader.OFDReader;
import org.ofdrw.reader.PageInfo;

import javax.imageio.ImageIO;
import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Locale;

/**
 * Renders GB/T 33190 OFD pages (including electronic stamps/seals) to PNG images
 * and extracts per-page UTF-8 text alongside a pages.tsv index and page-count.txt.
 *
 * Usage:
 *   java -Djava.awt.headless=true -cp ofdrw-renderer.jar cn.dsh.doc.ofd.RenderMain \
 *     <input.ofd> <out_dir> [max_pages] [max_total_bytes] [max_dim_px]
 */
public final class RenderMain {
    private static final double DEFAULT_PPM = 6.0; // ~152 DPI (A4 -> ~1260x1782 px)
    private static final double MIN_PPM = 1.0;

    private RenderMain() {}

    public static void main(String[] args) throws Exception {
        if (args.length < 2) {
            System.err.println(
                    "Usage: RenderMain <input.ofd> <out_dir> [max_pages] [max_total_bytes] [max_dim_px]"
            );
            System.exit(2);
        }

        Path ofdPath = Path.of(args[0]).toAbsolutePath();
        Path outDir = Path.of(args[1]).toAbsolutePath();
        int maxPages = clampInt(parseIntArg(args, 2, 200), 1, 500);
        long maxTotalBytes = Math.max(1_048_576L, parseLongArg(args, 3, 100_000_000L));
        int maxDimPx = clampInt(parseIntArg(args, 4, 5000), 256, 16000);

        if (!Files.isRegularFile(ofdPath)) {
            throw new IOException("OFD input file not found: " + ofdPath);
        }

        Path imagesDir = outDir.resolve("images");
        Files.createDirectories(imagesDir);

        initFonts();
        OFDReader.setZipFileMaxSize(Math.max(maxTotalBytes, 100_000_000L));

        StringBuilder tsv = new StringBuilder();
        int rendered = 0;
        long totalWrittenBytes = 0L;

        try (OFDReader reader = new OFDReader(ofdPath)) {
            List<PageInfo> pageList = reader.getPageList();
            int totalPages = pageList != null ? pageList.size() : reader.getNumberOfPages();
            int limit = Math.min(totalPages, maxPages);
            if (limit <= 0) {
                throw new IllegalStateException("OFD document contains no renderable pages");
            }

            ImageMaker imageMaker = new ImageMaker(reader, DEFAULT_PPM);
            imageMaker.config.setDrawBoundary(false);
            imageMaker.config.setClearStampBackground(true);

            ContentExtractor extractor = new ContentExtractor(reader);

            for (int i = 0; i < limit; i++) {
                double wMm = 210.0;
                double hMm = 297.0;
                if (pageList != null && i < pageList.size()) {
                    ST_Box box = pageList.get(i).getSize();
                    if (box != null) {
                        if (box.getWidth() > 1.0) {
                            wMm = box.getWidth();
                        }
                        if (box.getHeight() > 1.0) {
                            hMm = box.getHeight();
                        }
                    }
                }

                double maxSideMm = Math.max(wMm, hMm);
                double ppm = DEFAULT_PPM;
                if (maxSideMm * ppm > maxDimPx) {
                    ppm = Math.max(MIN_PPM, maxDimPx / maxSideMm);
                }
                imageMaker.setPPM(ppm);

                BufferedImage image = imageMaker.makePage(i);
                if (image == null || image.getWidth() <= 0 || image.getHeight() <= 0) {
                    throw new IllegalStateException("OFDRW failed to render page index " + i);
                }

                ByteArrayOutputStream pngBuf = new ByteArrayOutputStream(65536);
                if (!ImageIO.write(image, "png", pngBuf)) {
                    throw new IOException("No PNG ImageIO writer available");
                }
                byte[] pngBytes = pngBuf.toByteArray();
                if (totalWrittenBytes + pngBytes.length > maxTotalBytes) {
                    throw new IOException(
                            "OFD rendered output exceeded max_total_bytes budget (" + maxTotalBytes + " bytes)"
                    );
                }
                totalWrittenBytes += pngBytes.length;

                String imgName = i + ".png";
                Files.write(imagesDir.resolve(imgName), pngBytes);

                String pageText = extractPageText(extractor, i + 1);
                String txtName = "page-" + i + ".txt";
                byte[] txtBytes = pageText.getBytes(StandardCharsets.UTF_8);
                totalWrittenBytes += txtBytes.length;
                Files.write(outDir.resolve(txtName), txtBytes);

                int hasVisual = hasNonWhitePixels(image) ? 1 : 0;
                tsv.append(i)
                        .append('\t')
                        .append(String.format(Locale.ROOT, "%.2f", wMm))
                        .append('\t')
                        .append(String.format(Locale.ROOT, "%.2f", hMm))
                        .append('\t')
                        .append(imgName)
                        .append('\t')
                        .append(txtName)
                        .append('\t')
                        .append(hasVisual)
                        .append('\n');
                rendered++;
            }
        }

        Files.writeString(outDir.resolve("pages.tsv"), tsv.toString(), StandardCharsets.UTF_8);
        Files.writeString(outDir.resolve("page-count.txt"), rendered + "\n", StandardCharsets.UTF_8);
    }

    private static void initFonts() {
        try {
            FontLoader.enableSimilarFontReplace();
            FontLoader loader = FontLoader.getInstance();
            String envFonts = System.getenv("DSH_FONTS_DIR");
            String userHome = System.getProperty("user.home");
            String[] dirs = new String[]{
                    envFonts != null && !envFonts.isBlank() ? envFonts.trim() : null,
                    "/opt/dsh-fonts",
                    "/usr/local/share/fonts",
                    userHome != null && !userHome.isBlank() ? Path.of(userHome, ".fonts").toString() : null,
                    "/usr/share/fonts"
            };
            for (String dir : dirs) {
                if (dir == null || dir.isBlank()) {
                    continue;
                }
                Path p = Path.of(dir);
                if (Files.isDirectory(p)) {
                    try {
                        loader.scanFontDir(p);
                    } catch (Throwable ignored) {
                        // Continue scanning remaining font roots if one font file is malformed
                    }
                }
            }
        } catch (Throwable ignored) {
            // Fall back to OFDRW built-in font resolution
        }
    }

    private static String extractPageText(ContentExtractor extractor, int pageNumOneBased) {
        try {
            List<String> lines = extractor.getPageContent(pageNumOneBased);
            if (lines == null || lines.isEmpty()) {
                return "";
            }
            StringBuilder sb = new StringBuilder();
            for (String line : lines) {
                if (line != null && !line.isBlank()) {
                    if (sb.length() > 0) {
                        sb.append('\n');
                    }
                    sb.append(line.strip());
                }
            }
            return sb.toString();
        } catch (Throwable ignored) {
            return "";
        }
    }

    private static boolean hasNonWhitePixels(BufferedImage img) {
        int w = img.getWidth();
        int h = img.getHeight();
        int stepX = Math.max(1, w / 200);
        int stepY = Math.max(1, h / 200);
        for (int y = 0; y < h; y += stepY) {
            for (int x = 0; x < w; x += stepX) {
                int rgb = img.getRGB(x, y) & 0x00FFFFFF;
                if (rgb != 0x00FFFFFF) {
                    return true;
                }
            }
        }
        return false;
    }

    private static int parseIntArg(String[] args, int idx, int fallback) {
        if (idx >= args.length || args[idx] == null || args[idx].isBlank()) {
            return fallback;
        }
        try {
            return Integer.parseInt(args[idx].trim());
        } catch (NumberFormatException e) {
            return fallback;
        }
    }

    private static long parseLongArg(String[] args, int idx, long fallback) {
        if (idx >= args.length || args[idx] == null || args[idx].isBlank()) {
            return fallback;
        }
        try {
            return Long.parseLong(args[idx].trim());
        } catch (NumberFormatException e) {
            return fallback;
        }
    }

    private static int clampInt(int v, int lo, int hi) {
        return Math.max(lo, Math.min(hi, v));
    }
}
