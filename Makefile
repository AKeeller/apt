IMAGE ?= akeeller/apt-builder:trixie

TEST_IMAGES ?= debian:bookworm-slim debian:trixie-slim ubuntu:22.04 ubuntu:24.04 ubuntu:26.04

RUN = docker run --rm --user "$$(id -u):$$(id -g)" \
    -v "$(CURDIR)/scripts:/workspace/scripts:ro" \
    -v "$(CURDIR)/config:/workspace/config:ro" \
    -v "$(CURDIR)/packages:/workspace/packages:ro"

.PHONY: help image shell download build sign verify test test-signing serve

help:
	@printf '%s\n' \
	    'make help      Show available commands' \
	    'make build     Generate the unsigned local APT archive' \
	    'make download  Fetch and verify the pinned Debian packages' \
	    'make image     Build the Debian repository tools image' \
	    'make shell     Open a disposable Bash shell in the image' \
	    'make serve     Preview public/ on http://127.0.0.1:8080' \
	    'make sign      Build, sign and verify the archive locally' \
	    'make test      Test installation and removal in disposable containers' \
	    'make test-signing  Test CI signing with an offline disposable key' \
	    'make verify    Verify the existing signed archive'

image:
	docker build --tag "$(IMAGE)" .

# Keep the checkout and host keyring out of the interactive container.
shell: image
	docker run --rm -it "$(IMAGE)"

download: image
	mkdir -p build/downloads
	$(RUN) \
	    -v "$(CURDIR)/build/downloads:/workspace/build/downloads" \
	    "$(IMAGE)" bash scripts/download.sh

build: download
	mkdir -p public
	$(RUN) --network none \
	    -v "$(CURDIR)/build/downloads:/workspace/build/downloads:ro" \
	    -v "$(CURDIR)/keys/akeeller-archive-keyring.gpg:/workspace/keys/akeeller-archive-keyring.gpg:ro" \
	    -v "$(CURDIR)/web:/workspace/web:ro" \
	    -v "$(CURDIR)/public:/workspace/public" \
	    "$(IMAGE)" bash scripts/build.sh

sign: build
	bash scripts/sign.sh

verify:
	bash scripts/verify.sh

test: verify image
	@set -e; \
	version=$$($(RUN) --network none "$(IMAGE)" jq -er .version packages/smarthealth.json); \
	failed=0; \
	for image in $(TEST_IMAGES); do \
	    echo "Testing $$image"; \
	    docker run --rm -v "$(CURDIR)/public:/archive:ro" \
	        -v "$(CURDIR)/tests/install.sh:/install.sh:ro" \
	        "$$image" bash /install.sh "$$version" || failed=1; \
	done; \
	exit $$failed

# Exercise the CI signer on a copy of the current archive, without real secrets.
test-signing: image
	docker run --rm --network none \
	    -v "$(CURDIR)/scripts:/source/scripts:ro" \
	    -v "$(CURDIR)/tests:/source/tests:ro" \
	    -v "$(CURDIR)/public:/source/public:ro" \
	    "$(IMAGE)" bash /source/tests/sign-ci.sh

serve:
	test -f public/index.html
	python3 -m http.server 8080 --bind 127.0.0.1 --directory public
