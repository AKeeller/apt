IMAGE ?= akeeller/apt-builder:trixie

TEST_IMAGES ?= debian:bookworm-slim debian:trixie-slim ubuntu:22.04 ubuntu:24.04 ubuntu:26.04

BUILDER = docker run --rm --user "$$(id -u):$$(id -g)" \
    -v "$(CURDIR)/scripts:/workspace/scripts:ro" \
    -v "$(CURDIR)/config:/workspace/config:ro"

RUN = $(BUILDER) \
    -v "$(CURDIR)/packages:/workspace/packages:ro"

.PHONY: test-keyring-lifecycle test-keyring build-keyring check-updates add-package update-package test-packages help image shell download build sign verify test test-signing serve

help:
	@printf '%s\n' \
	    'make add-package REPO=owner/repo VERSION=X.Y.Z [PACKAGE=name]' \
	    'make update-package PACKAGE=name VERSION=X.Y.Z' \
	    'make check-updates  List newer stable releases without changing manifests' \
	    'make test-packages  Test manifest management offline' \
	    'make help      Show available commands' \
	    'make build-keyring  Build the standalone archive keyring package' \
	    'make test-keyring   Test the standalone keyring package offline' \
	    'make test-keyring-lifecycle  Exercise setup, rotation and recovery' \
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

add-package update-package: image
	$(BUILDER) -v "$(CURDIR)/packages:/workspace/packages" \
	    -e REPO -e PACKAGE -e VERSION "$(IMAGE)" python3 scripts/packages.py $@

check-updates: image
	$(RUN) "$(IMAGE)" python3 scripts/packages.py $@

test-packages: image
	$(BUILDER) --network none -v "$(CURDIR)/tests:/workspace/tests:ro" \
	    "$(IMAGE)" python3 -B -m unittest discover -s tests -p 'test_*.py'

download: image
	mkdir -p build/downloads
	$(RUN) \
	    -v "$(CURDIR)/build/downloads:/workspace/build/downloads" \
	    "$(IMAGE)" bash scripts/download.sh

KEYRING_BUILDER = $(BUILDER) --network none \
	    -v "$(CURDIR)/keyring:/workspace/keyring:ro" \
	    -v "$(CURDIR)/keys/akeeller-archive-keyring.gpg:/workspace/keys/akeeller-archive-keyring.gpg:ro"

test-keyring: image
	$(KEYRING_BUILDER) -v "$(CURDIR)/tests:/workspace/tests:ro" \
	    "$(IMAGE)" bash tests/keyring.sh

test-keyring-lifecycle: image
	bash tests/keyring-lifecycle.sh "$(IMAGE)"

build-keyring: image
	mkdir -p build/keyring
	$(KEYRING_BUILDER) \
	    -v "$(CURDIR)/build/keyring:/workspace/build/keyring" \
	    "$(IMAGE)" bash scripts/build-keyring.sh

build: download
	mkdir -p public
	$(KEYRING_BUILDER) \
	    -v "$(CURDIR)/packages:/workspace/packages:ro" \
	    -v "$(CURDIR)/build/downloads:/workspace/build/downloads:ro" \
	    -v "$(CURDIR)/web:/workspace/web:ro" \
	    -v "$(CURDIR)/public:/workspace/public" \
	    "$(IMAGE)" bash scripts/build.sh

sign: build
	bash scripts/sign.sh

verify:
	bash scripts/verify.sh

test: verify image
	@plan=$$($(RUN) --network none "$(IMAGE)" bash scripts/plan.sh) && \
	    printf '%s\n' "$$plan" | bash tests/matrix.sh $(TEST_IMAGES)

# Rebuild offline with a disposable signer and matching keyring package.
test-signing: image
	docker run --rm --network none \
	    -v "$(CURDIR)/packages:/source/packages:ro" \
	    -v "$(CURDIR)/config:/source/config:ro" \
	    -v "$(CURDIR)/keyring:/source/keyring:ro" \
	    -v "$(CURDIR)/web:/source/web:ro" \
	    -v "$(CURDIR)/build/downloads:/source/build/downloads:ro" \
	    -v "$(CURDIR)/scripts:/source/scripts:ro" \
	    -v "$(CURDIR)/tests:/source/tests:ro" \
	    -v "$(CURDIR)/public:/source/public:ro" \
	    "$(IMAGE)" bash /source/tests/sign-ci.sh

serve:
	test -f public/index.html
	python3 -m http.server 8080 --bind 127.0.0.1 --directory public
