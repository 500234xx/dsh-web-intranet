package cn.dsh.doc.ofd;

import org.ofdrw.font.FontName;
import org.ofdrw.layout.OFDDoc;
import org.ofdrw.layout.PageLayout;
import org.ofdrw.layout.element.Paragraph;

import java.nio.file.Files;
import java.nio.file.Path;

/**
 * Generates a minimal valid GB/T 33190 OFD document for build-time and health self-checks.
 * Usage: java -Djava.awt.headless=true -cp ofdrw-renderer.jar cn.dsh.doc.ofd.FixtureMain <out.ofd> [text]
 */
public final class FixtureMain {
    private FixtureMain() {}

    public static void main(String[] args) throws Exception {
        if (args.length < 1 || args[0] == null || args[0].isBlank()) {
            System.err.println("Usage: FixtureMain <output.ofd> [text]");
            System.exit(2);
        }
        Path outPath = Path.of(args[0]).toAbsolutePath();
        if (outPath.getParent() != null) {
            Files.createDirectories(outPath.getParent());
        }
        String text = (args.length >= 2 && args[1] != null && !args[1].isBlank())
                ? args[1]
                : "OFD Self-Check Fixture";

        try (OFDDoc ofdDoc = new OFDDoc(outPath)) {
            ofdDoc.setDefaultPageLayout(PageLayout.A4());
            Paragraph p = new Paragraph(text, 5.5, FontName.SimSun.font());
            ofdDoc.add(p);
        }

        if (!Files.isRegularFile(outPath) || Files.size(outPath) <= 0) {
            throw new IllegalStateException("Failed to write OFD fixture: " + outPath);
        }
    }
}
