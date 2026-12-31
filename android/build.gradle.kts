import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("com.android.application") version "8.13.2"
    id("org.jetbrains.kotlin.android") version "2.2.21"
    id("com.chaquo.python") version "17.2.0"
}

val release = Regex("\\d+\\.\\d+\\.\\d+").find(providers.fileContents(layout.projectDirectory.file("../scripts/_version.py")).asText.get())!!.value

android {
    namespace = "io.github.aaronjs99.grandealpha"
    compileSdk = 36
    ndkVersion = "28.2.13676358"
    defaultConfig {
        applicationId = "io.github.aaronjs99.grandealpha"
        minSdk = 26
        targetSdk = 36
        versionName = release
        versionCode = release.split(".").fold(0) { code, part -> code * 1000 + part.toInt() }
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") } // Chaquopy checks the hashes of the first one only.
    }
    androidResources.localeFilters += "en"
    dependenciesInfo.includeInApk = false // A block that only Google can read.
    val keystore = providers.gradleProperty("grandeKeystore")
    if (keystore.isPresent) {
        signingConfigs.create("release") {
            storeFile = file(keystore.get())
            storePassword = providers.gradleProperty("grandeKeystorePassword").get()
            keyAlias = providers.gradleProperty("grandeKeyAlias").get()
            keyPassword = providers.gradleProperty("grandeKeyPassword").get()
        }
        buildTypes.getByName("release").signingConfig = signingConfigs.getByName("release")
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

kotlin { compilerOptions { jvmTarget = JvmTarget.JVM_17 } }

dependencies {
    implementation("androidx.activity:activity:1.13.1")
    implementation("androidx.core:core:1.18.0")
    implementation("androidx.webkit:webkit:1.18.0")
}
configurations.configureEach { exclude("androidx.profileinstaller") } // It would add a receiver open to other apps.

chaquopy {
    defaultConfig {
        version = "3.13"
        pip {
            options("--no-deps", "--find-links", file("wheels").path)
            install("-r", "requirements.txt")
        }
        pyc { src = true; pip = true }
    }
    sourceSets.getByName("main") { srcDir("build/engine") }
}

/** The engine is this repository's own package, without the parts that need a desktop. */
val engine by tasks.registering(Sync::class) {
    into("build/engine")
    from("../scripts") {
        into("grande_alpha")
        include("**/*.py")
        exclude("app.py", "cli.py", "assets", "desktop", "interfaces/cli", "ui", "windows")
    }
}
tasks.named { Regex("merge.*PythonSources").matches(it) }.configureEach { dependsOn(engine) }
tasks.named { Regex("install.*PythonRequirements").matches(it) }.configureEach { inputs.dir("wheels") }

val page by tasks.registering(Exec::class) {
    commandLine("python3.13", "page/build.py", "index.html")
    inputs.files("page/build.py", "page/rehearsal.py", fileTree("page/src"), fileTree("../scripts") { include("**/*.py") })
    outputs.dir("page/dist")
}

/** The page, and the licence texts of all that the app contains. */
abstract class PageAssets : DefaultTask() {
    @get:InputFile abstract val page: RegularFileProperty
    @get:InputFiles abstract val licences: ConfigurableFileCollection
    @get:InputFiles abstract val packages: ConfigurableFileCollection
    @get:OutputDirectory abstract val folder: DirectoryProperty

    @TaskAction
    fun write() {
        val out = folder.get().asFile
        page.get().asFile.copyTo(out.resolve("index.html"), overwrite = true)
        val names = listOf("LICENSE", "LICENCE", "COPYING").map { "common/*.dist-info/**/$it*" }
        val texts = licences.map { it.readText() } + packages.asFileTree.matching { include(names) }.sorted().map { "== ${it.path.substringAfter("common/").substringBefore(".dist-info")}\n\n${it.readText()}" }
        out.resolve("licences.txt").writeText(texts.joinToString("\n\n"))
    }
}

androidComponents.onVariants { variant ->
    val name = variant.name.replaceFirstChar(Char::uppercase)
    val assets = tasks.register<PageAssets>("page${name}Assets") {
        dependsOn(tasks.named("page"))
        page = file("page/dist/index.html")
        licences.from("../LICENSE", "../NOTICE", "../assets/licences/OFL.txt", "wheels/licences.txt")
        packages.from(tasks.named("install${name}PythonRequirements"))
    }
    variant.sources.assets?.addGeneratedSourceDirectory(assets, PageAssets::folder)
}
