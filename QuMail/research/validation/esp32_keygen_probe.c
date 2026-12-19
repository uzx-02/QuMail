/* Standalone OpenSSL experiment. No QuMail vault, identity or provider access. */
#include <stdio.h>
#include <string.h>
#include <openssl/crypto.h>
#include <openssl/err.h>
#include <openssl/evp.h>
#include <openssl/rand.h>

int main(int argc, char **argv) {
    const char *algorithms[] = {"ED25519", "ML-DSA-65", "X25519", "ML-KEM-768"};
    unsigned char sample[32];
    if (argc != 2) {
        fprintf(stderr, "Usage: esp32_keygen_probe RAW_SAMPLE_FILE\n");
        return 2;
    }
    FILE *input = fopen(argv[1], "rb");
    if (!input) return 2;
    size_t count = fread(sample, 1, sizeof sample, input);
    fclose(input);
    if (count != sizeof sample) {
        fprintf(stderr, "Need 32 sample bytes\n");
        return 2;
    }

    int result = 1;
    OSSL_LIB_CTX *ctx = OSSL_LIB_CTX_new();
    if (!ctx) goto done;
    /* NULL entropy requests normal provider entropy. Sample is additional input. */
    EVP_RAND_CTX *private_rng = RAND_get0_private(ctx);
    if (!private_rng || EVP_RAND_reseed(private_rng, 0, NULL, 0,
                                        sample, sizeof sample) != 1) goto done;
    printf("%s\nPrivate RNG reseed accepted 32 supplemental bytes\n",
           OpenSSL_version(OPENSSL_VERSION));
    for (size_t i = 0; i < sizeof algorithms / sizeof algorithms[0]; i++) {
        EVP_PKEY *key = EVP_PKEY_Q_keygen(ctx, NULL, algorithms[i]);
        if (!key) goto done;
        EVP_PKEY_CTX *check = EVP_PKEY_CTX_new_from_pkey(ctx, key, NULL);
        int valid = check && EVP_PKEY_pairwise_check(check) == 1;
        EVP_PKEY_CTX_free(check);
        EVP_PKEY_free(key);
        if (!valid) goto done;
        printf("%s pairwise check PASS\n", algorithms[i]);
    }
    result = 0;
done:
    if (result) ERR_print_errors_fp(stderr);
    OPENSSL_cleanse(sample, sizeof sample);
    OSSL_LIB_CTX_free(ctx);
    return result;
}
