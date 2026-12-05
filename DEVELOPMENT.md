# Development documentation

This documentation provides guidance on developer workflows for working with the code in this repository.

Table of Contents:

* [Development Environment Setup](#development-environment-setup)
* [The Development Loop](#the-development-loop)
   * [Submitter Development Workflow](#submitter-development-workflow)
      * [Running the Plug-In](#running-the-plug-in)
      * [Making Code Changes](#making-submitter-code-changes)
      * [Testing the Submitter](#testing-the-submitter)
   * [Adaptor Development Workflow](#adaptor-development-workflow)
      * [Running the Adaptor Locally](#running-the-adaptor-locally)
      * [Running the Adaptor on a Farm](#running-the-adaptor-on-a-farm)
      * [Testing the Adaptor](#testing-the-adaptor)
   * [Submitter Installer Development Workflow](#submitter-installer-development-workflow)
      * [Build the package](#build-the-package)
      * [Build the installer](#build-the-installer)
      * [Test a local installer](#test-a-local-installer)

## Development Environment Setup

To develop the Python code in this repository you will need:

1. Python 3.9 or higher. We recommend [mise](https://github.com/jdx/mise) if you would like to run more than one version
   of Python on the same system. When running unit tests against all supported Python versions, for instance.
2. The [hatch](https://github.com/pypa/hatch) package installed (`pip install --upgrade hatch`) into your Python environment.
3. An install of a supported version of Maya.
4. A valid AWS Account.
5. An AWS Deadline Cloud Farm to run jobs on. We recommend following the quickstart in the Deadline Cloud console to create a
   Queue with the default Queue Environment, and a Service Managed Fleet.

You can develop on a Linux, MacOS, or Windows workstation.

## Software Architecture

If you are not already familiar with the architecture of the Maya submitter plugin and adaptor application in this repository
then we suggest going over the [software architecture](docs/software_arch.md) for an overview of the components and how they function.

## The Development Loop

We have configured [hatch](https://github.com/pypa/hatch) commands to support a standard development loop. You can run the following
from any directory of this repository:

* `hatch build` - To build the installable Python wheel and sdist packages into the `dist/` directory.
* `hatch run test` - To run the PyTest unit tests found in the `test/unit` directory. See [Testing](#testing).
* `hatch run all:test` - To run the PyTest unit tests against all available supported versions of Python.
* `hatch run lint` - To check that the package's formatting adheres to our standards.
* `hatch run fmt` - To automatically reformat all code to adhere to our formatting standards.
* `hatch shell` - Enter a shell environment that will have Python set up to import your development version of this package.
* `hatch env prune` - Delete all of your isolated workspace [environments](https://hatch.pypa.io/1.12/environment/)
   for this package.
* `hatch run install` - Install the DeadlineCloudForMaya plugin from this repository into a temporary directory within this repository.
* `hatch run installer:build-installer` - To build the submitter installer for Maya into the root directory

Note: Hatch uses [environments](https://hatch.pypa.io/1.12/environment/) to isolate the Python development workspace
for this package from your system or virtual environment Python. If your build/test run is not making sense, then
sometimes pruning (`hatch env prune`) all of these environments for the package can fix the issue.

Note: Fetch tags to ensure the correct openjd version is detected:
```bash
git fetch --tags
```

### Submitter Development Workflow

The submitter plug-in generates job bundles to submit to AWS Deadline Cloud. Developing a change
to the submitter involves iteratively changing the plug-in code, then running the plug-in within Maya
to generate or submit a job bundle, inspecting the generated job bundle to ensure that it is as you expect,
and ultimately running that job to ensure that it works as desired.

#### Running the Plug-In

First, create a development installation of the submitter plug-in by running:

```bash
hatch run install
```

This will create a `/plugin_env` directory in this repository with the submitter plug-in and all of its
dependencies installed into it. Then, activate the hatch shell environment, set the environment variable to enable
developer options in the plugin, and run maya:

```bash
# Linux
hatch shell
export DEADLINE_ENABLE_DEVELOPER_OPTIONS=true
maya
```

```powershell
# Windows
hatch shell
$env:DEADLINE_ENABLE_DEVELOPER_OPTIONS = "true"
maya
```

**Note:** The `hatch shell` environment sets `MAYA_ENV_DIR` to point to `plugin_env/`, which causes Maya to load
the development version of the plug-in. You must launch Maya from within `hatch shell` for this to work.

You will need to load the plug-in within Maya once the application has completed loading. In the main menu bar, go to
Windows > Settings/Preferences > Plug-In Manager and you will find that `DeadlineCloudForMaya.py` is available as a
plug-in.

 Check the checkbox to have Maya load the plug-in and create the AWSDeadline tray for you. Click the icon on
the tray to open the submitter.

You can use the "Export Bundle" option in the submitter to save the job bundle for a submission to your local disk
to inspect it, or the "Submit" button (after selecting your Deadline Cloud Farm and Queue in the submitter UI) to
submit the job to your farm to run.

#### Making Submitter Code Changes

Whenever you modify code for the plug-in, or one of its supporting Python libraries, you will need to re-run
the `hatch run install` to repackage the changes, and then uncheck then check the option to load the plug-in in
Maya's Plug-In Manager; if you do not reload the plug-in in Maya, then your changes will not take effect.

#### Testing the Submitter

The tests for the plug-in have two forms:

1. Unit tests - Small tests that are narrowly focused on ensuring that function-level behavior of the
   implementation behaves as it is expected to. These can always be run locally on your workstation without
   requiring an AWS account.
2. Integration tests - In-application tests that verify that job submissions generate expected job bundles.

##### Unit Tests

Unit tests are all located under the `test/unit/deadline_submitter_for_maya` directory of this repository. If you are adding
or modifying functionality, then you will almost always want to be writing one or more unit tests to demonstrate that your
logic behaves as expected and that future changes do not accidentally break your change.

To run the unit tests, simply use hatch:

```bash
hatch run test
```

##### Integration Tests
###### Submitter GUI Tests

The tests in `test/integ_gui` interact with the real submitter dialog in GUI Maya.
They export and compare job bundles, override the frame range, and submit to a local
mock Deadline Cloud service.

On Linux with full GUI Maya installed and licensed, install the developer submitter
and run the suite on an isolated virtual desktop:

```bash
hatch run install --maya-version 2027
export MAYA_EXECUTABLE=/usr/autodesk/maya2027/bin/maya
hatch run integ-gui:test-linux -- --basetemp /tmp/maya-gui-tests -rA
```

See [the GUI test README](test/integ_gui/README.md) for Linux desktop dependencies,
licensing, Windows instructions, and failure artifacts.

###### Job Bundle Output Tests

Job Bundle Output tests are built in to the plug-in itself. They are available as the `TEST` button in the AWSDeadline
shelf when you run Maya with the environment variable `DEADLINE_ENABLE_DEVELOPER_OPTIONS=true`. If you are adding
or modifying functionality that will affect the content of a generated job bundle then you will likely want to
be writing or modifying an integration test for your change.

To run the Job Bundle Output tests:
1. Select the `TEST` button from the AWSDeadline shelf; and then
2. Select the `/job_bundle_output_tests` directory within this repository.

The test results will be saved to a file called `test-job-bundle-results.txt` within the test directory
that you selected.

###### Automated Integration Tests
Submitter integration tests are located under `test/integ/test_maya_submitters.py`. If you are adding
or modifying functionality, then you will want to be writing one or more integ tests to demonstrate that your
logic behaves as expected and that future changes do not accidentally break your change.

The Arnold, Redshift, and V-Ray adaptor cases render each fixture directly in a
separate Maya process before rendering it through the adaptor. This provides an
independent reference from the same Maya/renderer version and platform, rather
than requiring new renderers to reproduce pixels saved by older macOS versions.
The reference process exits before the adaptor starts, releasing its license.
Arnold authorization failures abort the test instead of producing watermarks.
The explicit native-render license checks cover Arnold only; V-Ray and Redshift
retain their existing adaptor error handling and image checks.

Linux setup restores the system PIT after updating MayaIO's bundled PIT.
Successful registration is cached per Maya version using the MtoA checksum,
Arnold license version, license endpoint, and bundled PIT hash. A changed PIT
(including one replaced by reinstalling MayaIO) invalidates the cache.

Detailed comparisons bound RMS channel error to two intensity levels in every
64-pixel region. This permits sparse sampling noise without letting a localized
render defect disappear into the whole-image average. A separate comparison to
the historical images at 32×18 resolution checks overall composition and color.
The Maya software-renderer case retains its per-pixel comparison. Failed comparisons
include dimensions, error statistics, and a rendered preview in the test logs.

To run the integ tests, you need to:
1. Install Maya 2025
2. Install Redshift for Maya 2025
3. Add `mayapy` executable to the PATH:
   
   For example, default path of mayapy on OSX is 

   ```
   /Applications/Autodesk/maya2025/Maya.app/Contents/MacOS
   ```

   So you can run:
   ```
   export PATH="/Applications/Autodesk/maya2025/Maya.app/Contents/MacOS:$PATH"
   ```
4. Navigate to your local checkout of this repository:
   ```
   cd </path/to/deadline-cloud-for-maya>
   ```
5. Install your local `deadline-cloud-for-maya` repository into Maya's Python environment:
   ```
   mayapy -m pip install -e . --force-reinstall
   ```
6. Install the testing dependencies into Maya's Python environment:
   ```
   mayapy -m pip install -r requirements-testing.txt
   ```
7. Install the integration testing dependencies into Maya's Python environment:
   ```
   mayapy -m pip install -r requirements-integ-testing.txt
   ```
8. Use hatch to run submitter tests:
   ```bash
   hatch run integ:test_submitters
   ```
9. (Optional) Use hatch to run all integ tests:
   ```bash
   hatch run integ:test
   ```

### Adaptor Development Workflow

The maya adaptor is a command-line application (named `maya-openjd`) that interfaces with the Maya application.
You will need the `maya` executable available in your PATH for the adaptor to be able to run Maya.

When developing a change to the Maya adaptor we recommend primarily running the adaptor locally on your workstation,
and running and adding to the unit tests until you are comfortable that your change looks like it is working as you expect.
Testing locally like this will allow you to iterate faster on your change than the alternative of testing by
submitting jobs to Deadline Cloud to run using your modified adaptor. Then, test it out on a real render farm only once
you think that your change is functioning as you'd like.

#### Schema Versioning and the Integration Data Interface Version

The adaptor uses two JSON schema files to define the contract between the Maya submitter (running on artist workstations)
and the Maya adaptor (running on cloud render workers):

- `src/deadline/maya_adaptor/MayaAdaptor/schemas/init_data.schema.json` - Defines the initialization data passed once when the adaptor starts
- `src/deadline/maya_adaptor/MayaAdaptor/schemas/run_data.schema.json` - Defines the per-task data passed for each frame/task to render

**Important:** Whenever you modify either of these schema files, you **must** also update the `integration_data_interface_version`
in `src/deadline/maya_adaptor/MayaAdaptor/adaptor.py` following semantic versioning. 


#### Running the Adaptor Locally

To run the adaptor you will first need to create two files:

1. An `init-data.yaml` (or `init-data.json`) file that contains the information passed to the adaptor
   during its initialization phase. The schema for this file can be found at
   `src/deadline/maya_adaptor/MayaAdaptor/schemas/init_data.schema.json`, and examples of init data can
   be found in the `template.yaml` files spread throughout this repository.
2. A `run-data.yaml` (or `run-data.json`) file that contains the information passed to the adaptor
   to do a single Task run. The schema for this file can be found at
   `src/deadline/maya_adaptor/MayaAdaptor/schemas/run_data.schema.json`, and examples of run data can
   be found in the `template.yaml` files spread throughout this repository.

To run the adaptor once you have created an `init-data.yaml` and `run-data.yaml` file to test with:

1. Ensure that `maya` can be run directly in your terminal by putting its location in your PATH environment variable.
2. Enter the hatch shell development environment by running `hatch shell`
3. Run the `maya-openjd` commmand-line with arguments that exercise your code change.

The adaptor has two modes of operation:

1. Running directly via the `maya-openjd run` subcommand; or
2. Running as a background daemon via subcommands of the `maya-openjd daemon` subcommand.

We recommend primarily developing using the `maya-openjd run` subcommand as it is simpler to operate
for rapid development iterations, but that you should also ensure that your change works with the background
daemon mode with multiple `run` commands before calling your change complete.

The basic command to run the `maya-openjd` run command will look like:

```bash
maya-openjd run \
  --init-data file://<absolute-path-to-init-data.yaml> \
  --run-data file://<absolute-path-to-run-data.yaml>
```

The equivalent run with the `maya-openjd daemon` subcommand looks like:

```bash
# The daemon start command requires that the connection-info file not already exist.
test -f connection-info.json || rm connection-info.json

# This starts up a background process running the adaptor, and runs the `on_init` and `on_start`
# methods of the adaptor.
maya-openjd daemon start \
  --init-data file://<absolute-path-to-init-data.yaml> \
  --connection-file file://connection-info.json

# This connects to the already running adaptor, via the information in the connection-info.json file,
# and runs the adaptor's `on_run` method.
# When testing, we suggest doing multiple "daemon run" commands with different inputs before
# running "daemon stop". This will help identify problems caused by data carrying over from a previous
# run.
maya-openjd daemon run \
  --run-data file://<absolute-path-to-run-data.yaml> \
  --connection-file file://connection-info.json

# This connects to the already running adaptor to instruct it to shutdown the maya application
# and then exit.
maya-openjd daemon stop \
  --connection-file file://connection-info.json
```

#### Running the Adaptor on a Farm

If you have made modifications to the adaptor and wish to test your modifications on a live Deadline Cloud Farm
with real jobs, then we recommend using a [Service Managed Fleet](https://docs.aws.amazon.com/deadline-cloud/latest/userguide/smf-manage.html)
for your testing. We recommend performing this style of test if you have made any modifications that might interact with Deadline Cloud's
job attachments feature, or that could interact with path mapping in any way. We have implemented a developer feature in the Maya submitter
plug-in that submits the Python wheel files for your modified adaptor along with your job submission and uses the modified adaptor to
run the submitted job.

You'll need to perform the following steps to substitute your build of the adaptor for the one in the service.

1. Using the submitter development workflow (See [Running the Plug-In](#running-the-plug-in)), make sure that you are
   running Maya with `DEADLINE_ENABLE_DEVELOPER_OPTIONS=true` enabled.
2. Clone the [deadline-cloud](https://github.com/aws-deadline/deadline-cloud) and
   [openjd-adaptor-runtime-for-python](https://github.com/OpenJobDescription/openjd-adaptor-runtime-for-python) repositories beside
   this one, and ensure that you `git checkout release` in each to checkout the latest `release` branch.
3. Build wheels for `openjd_adaptor_runtime`, `deadline` and `deadline_cloud_for_maya`, place them in the `wheels/` folder in `deadline-cloud-for-maya`.
   A script is provided to do this, just execute from `deadline-cloud-for-maya`:

   ```bash
   # If you don't have the build package installed already
   $ pip install build
   ...
   $ ./scripts/build_wheels.sh
   ```

   Wheels should have been generated in the `wheels/` folder:

   ```bash
   ls ./wheels
   deadline_cloud_for_maya-<version>-py3-none-any.whl
   deadline-<version>-py3-none-any.whl
   openjd_adaptor_runtime-<version>-py3-none-any.whl
   ```

4. Open the Maya integrated submitter, and in the Job-Specific Settings tab, enable the option 'Include Adaptor Wheels'. This option is only visible when the environment variable `DEADLINE_ENABLE_DEVELOPER_OPTIONS` is set to `true`. Then submit your test job.

**Note:** The `wheels/` generated folder need to be copied into `plugin_env/wheels/` after each `hatch run install` for the submitter plug-in dependencies. This ensures local adaptor changes are reflected on your local Maya instance launched in `hatch shell`.

#### Testing the Adaptor
##### Unit Tests
Unit tests are all located under the `test/deadline_submitter_for_maya/unit` directory of this repository. If you are adding
or modifying functionality, then you will almost always want to be writing one or more unit tests to demonstrate that your
logic behaves as expected and that future changes do not accidentally break your change.

To run the unit tests, simply use hatch:

```bash
hatch run test
```

##### Integration Tests
Adaptor integration tests are located under `test/integ/test_maya_adaptors.py`. If you are adding
or modifying functionality, then you will want to be writing one or more integ tests to demonstrate that your
logic behaves as expected and that future changes do not accidentally break your change.

To run the integ tests, you need to:
1. Install Maya 2025
2. Install Redshift 2025
3. Add `mayapy` executable to the PATH:
   
   For example, default path of mayapy on OSX is 

   ```
   /Applications/Autodesk/maya<version>/Maya.app/Contents/MacOS
   ```
4. Navigate to your local checkout of this repository:
   ```
   cd </path/to/deadline-cloud-for-maya>
   ```
5. Install your local `deadline-cloud-for-maya` repository into Maya's Python environment:
   ```
   mayapy -m pip install -e . --force-reinstall
   ```
6. Install the testing dependencies into Maya's Python environment:
   ```
   mayapy -m pip install -r requirements-testing.txt
   ```
7. Install the integration testing dependencies into Maya's Python environment:
   ```
   mayapy -m pip install -r requirements-integ-testing.txt
   ```
8. Add Maya's Python's `bin/` folder to your `PATH`:

   For example, the default path on OSX is
   ```
   /Applications/Autodesk/maya2025/Maya.app/Contents/Frameworks/Python.framework/Versions/Current/bin/
   ```

   So you can run:
   ```
   export PATH="/Applications/Autodesk/maya2025/Maya.app/Contents/Frameworks/Python.framework/Versions/Current/bin/:$PATH"
   ```
9. Use hatch to run all adaptor tests:
   ```bash
   hatch run integ:test_adaptors_all
   ```
10. Use hatch to run adaptor tests for a specific maya renderer plugin:
   ```bash
   hatch run integ:test_adaptors_maya
   ```
   or 
   ```bash
   hatch run integ:test_adaptors_redshift
   ```

11. (Optional) Use hatch to run all integ tests:
   ```bash
   hatch run integ:test
   ```

### Automated Releases

`Release: Bump` checks mainline every Monday at 14:00 UTC and opens a version-bump
PR when releasable changes exist. A manual dispatch can select `auto`, `patch`,
`minor`, or `major`. The bump PR still follows the normal review and merge process.

After its changelog change merges, `Release: Prepare` tags the release and runs
code quality, the Linux/Windows CodeBuild integration tests, and both submitter
GUI suites against that tag. The GUI suites run serially using the existing
developer-license tunnel. Both workflows use `queue: max` in the shared
`maya-gui-tests` concurrency group: up to 100 jobs can wait without a later
push replacing a queued release test. Only one GUI job runs at a time; arrivals
beyond the queue limit are cancelled. All of these tests must pass before installers are
staged and the package is published to CodeArtifact, which starts the Conda
adaptor build. Preparation does not create a GitHub Release or publish to PyPI.

`Release: Publish` polls every six hours for the tag's `maya-openjd` package in
the public Conda manifest for `linux-64`. A missing package publishes nothing;
after ten days, the readiness check fails. A successful preparation run for the
same release must also exist. Once ready, the workflow releases the staged
installers, creates the GitHub Release, and publishes to PyPI. An already
published GitHub Release is a no-op; if PyPI fails afterward, rerun that failed
job. The publish workflow filename and `release` environment remain unchanged
for the PyPI trusted publisher.

To retry preparation, dispatch `Release: Prepare` from mainline with the tag.
To check a specific pending release, dispatch `Release: Publish` with the tag.
The optional `force_publish` path requires successful preparation and
`release-gate` approval before bypassing Conda availability. There is no routine
`IsCondaReady` approval.

Before considering a release validated, check the preparation's render results:
image mismatches, missing output images, and disconnected requested render
layers now fail the tests rather than silently passing. Validate the first
prepare/publish cycle after these workflow changes merge. Workflow development
and ordinary test runs do not exercise the public publication steps.

### Submitter Installer Development Workflow

#### Prerequisites
- Install [InstallBuilder](https://installbuilder.com/)

#### Build the package

```bash
hatch build
```

#### Build the installer

```bash
hatch run installer:build-installer --local-dev --platform <PLATFORM> [--install-builder-location <LOCATION> --output-dir <DIR>]
```

Run `hatch run installer:build-installer -h` to see the full list of arguments.

The installer resolves dependencies with the pinned `uv` build tool rather than the
builder's Python environment. Python 3.10–3.13 share a dependency tree with compiled
extensions for each interpreter. Maya 2023 (Python 3.9) uses a separate tree under
`scripts/_python_compat/3_9`, selected by the plugin before it imports the Deadline
client. This preserves the client's Python-specific SDK requirements and avoids
shipping dependencies that require a newer Python.

Validate the dependency archive without InstallBuilder or a Maya license:

```bash
hatch run installer:python pipeline/validate-dependency-bundle.py
```

The validator needs the supported Python interpreters installed and discoverable
by `uv`. It checks dependency metadata and imports the shipped client and compiled
extensions under Python 3.9–3.13. Use `--python 3.9` (repeatable) to check a subset.
The **Installer dependency compatibility** workflow calls the shared
`reusable_dependency_bundle_smoke.yml` workflow on Linux, Windows, and macOS
when dependency declarations or bundle code change. It checks the shared tree
under Python 3.10–3.13 and exports the exact Python 3.9 payload from the installer
archive for a separate shared smoke-test call.

#### Test a local installer
```bash
hatch run test-installer
```
