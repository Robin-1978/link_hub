import java.io.*;
import java.nio.file.*;
import java.util.Properties;

// Use the same Java properties syntax as Android Gradle. Passwords go to
// apksigner's stdin, never to command arguments, logs or build artifacts.
class SignApk {
    public static void main(String[] args) throws Exception {
        Path config = Path.of(args[0]).toAbsolutePath();
        Properties keys = new Properties();
        try (InputStream input = Files.newInputStream(config)) {
            keys.load(input);
        }
        for (String field : new String[]{"storeFile", "keyAlias", "storePassword", "keyPassword"}) {
            if (keys.getProperty(field, "").isBlank()) {
                throw new IllegalArgumentException("Missing signing field " + field);
            }
        }
        Path store = config.resolveSibling(keys.getProperty("storeFile"));
        Process signer = new ProcessBuilder(
            args[1], "sign", "--ks", store.toString(), "--ks-key-alias", keys.getProperty("keyAlias"),
            "--ks-pass", "stdin", "--key-pass", "stdin", "--v4-signing-enabled", "false",
            "--out", args[3], args[2]
        ).redirectOutput(ProcessBuilder.Redirect.DISCARD).redirectError(ProcessBuilder.Redirect.DISCARD).start();
        try (PrintWriter passwords = new PrintWriter(signer.getOutputStream())) {
            passwords.println(keys.getProperty("storePassword"));
            passwords.println(keys.getProperty("keyPassword"));
        }
        if (signer.waitFor() != 0) throw new IOException("APK signing failed");
    }
}
