"""Generate the original sample study material in sample_data/ (PDF, DOCX, transcript, Markdown).

All text below was written for this project, so it can be freely used in demos.
Run:  python scripts/make_sample_data.py
"""
from __future__ import annotations

from pathlib import Path

from docx import Document
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

OUT = Path(__file__).resolve().parent.parent / "sample_data"

ML_SECTIONS = [
    ("What is Machine Learning", [
        "Machine learning is a branch of artificial intelligence in which computers learn patterns from data instead "
        "of following hand-written rules. A machine learning model is a mathematical function whose parameters are "
        "adjusted during training so that its predictions match known examples.",
        "Training data is the collection of examples that the model learns from. Each example is described by "
        "features, which are measurable properties such as the size of a house or the number of rooms. The value the "
        "model must predict is called the label or target.",
        "For example, an email filter learns from thousands of emails that were already marked as spam or not spam. "
        "After training, the filter can classify new emails that it has never seen before.",
        "It is important to remember that a model is only as good as its data. Biased or noisy training data leads "
        "to biased or unreliable predictions.",
    ]),
    ("Supervised Learning", [
        "Supervised learning is a type of machine learning in which every training example has a correct label. The "
        "algorithm learns a mapping from features to labels by minimising the difference between its predictions "
        "and the true labels.",
        "Classification is a supervised task where the label is a category, such as spam or not spam. Regression is "
        "a supervised task where the label is a continuous number, such as the price of a house.",
        "Linear regression is a simple regression algorithm that fits a straight line through the data. Decision "
        "trees are models that split the data into branches using simple yes-or-no questions about the features.",
        "For example, a bank can use classification to predict whether a loan applicant is likely to repay, based "
        "on income, existing debt and credit history.",
    ]),
    ("Unsupervised Learning", [
        "Unsupervised learning is a type of machine learning that works with data that has no labels. The goal is "
        "to discover hidden structure, such as groups of similar examples.",
        "Clustering is an unsupervised technique that groups similar data points together. K-means is a popular "
        "clustering algorithm that assigns each point to the nearest of k cluster centres and then moves the "
        "centres to the average of their points.",
        "Dimensionality reduction is a technique that compresses many features into a few informative ones. "
        "Principal component analysis is a common method for dimensionality reduction.",
        "For example, an online shop can use clustering to find groups of customers with similar buying habits "
        "and then design a targeted offer for each group.",
    ]),
    ("Overfitting and Generalisation", [
        "Overfitting is a problem in which a model memorises the training data, including its noise, and therefore "
        "performs poorly on new data. Underfitting is the opposite problem, where the model is too simple to "
        "capture the real pattern.",
        "Generalisation is the ability of a model to make accurate predictions on data it has not seen during "
        "training. Good generalisation is the real goal of machine learning.",
        "To detect overfitting, the data is split into a training set and a test set. The test set is kept aside "
        "and is only used to measure how well the final model generalises.",
        "Regularisation is a technique that adds a penalty for model complexity, which reduces overfitting. Using "
        "more training data and cross-validation also helps, because the model sees more varied examples.",
    ]),
    ("Evaluating Models", [
        "Accuracy is the fraction of predictions that are correct. Accuracy can be misleading when one class is "
        "much more common than the other.",
        "Precision is the fraction of positive predictions that are actually positive. Recall is the fraction of "
        "actual positive cases that the model correctly finds. A medical test for a rare disease should have high "
        "recall, because missing a sick patient is costly.",
        "A confusion matrix is a table that counts true positives, false positives, true negatives and false "
        "negatives. Cross-validation is a method that repeatedly splits the data into different training and "
        "validation folds and averages the results, which gives a more reliable estimate of performance.",
        "Remember that the evaluation metric should match the real-world cost of mistakes.",
    ]),
]

WATER_SECTIONS = [
    ("The Water Cycle", [
        "The water cycle is the continuous movement of water between the oceans, the atmosphere and the land. "
        "The energy that drives the water cycle comes from the Sun, and gravity pulls the water back down.",
        "The total amount of water on Earth stays almost the same; it simply changes state between liquid, "
        "vapour and ice as it moves through the cycle.",
    ]),
    ("Evaporation and Transpiration", [
        "Evaporation is the process in which liquid water is heated by the Sun and turns into water vapour. Most "
        "evaporation happens from the surface of the oceans.",
        "Transpiration is the release of water vapour from the leaves of plants. Evapotranspiration is the "
        "combined term for evaporation and transpiration from the land surface.",
        "For example, on a hot and windy day a puddle disappears quickly because evaporation is faster.",
    ]),
    ("Condensation and Precipitation", [
        "Condensation is the process in which water vapour cools and changes back into tiny liquid droplets. "
        "These droplets gather around dust particles and form clouds.",
        "Precipitation is water that falls from clouds to the ground as rain, snow, sleet or hail. Precipitation "
        "happens when cloud droplets join together and become too heavy to stay in the air.",
    ]),
    ("Collection and Groundwater", [
        "Collection is the stage in which water gathers in oceans, lakes, rivers and glaciers. Surface runoff is "
        "water that flows over the land into streams and rivers.",
        "Infiltration is the process in which water soaks into the soil. Groundwater is water stored underground "
        "in porous rock layers called aquifers, and it can stay there for thousands of years.",
        "It is important to protect aquifers because many cities depend on groundwater for drinking water.",
    ]),
]

PHOTOSYNTHESIS_TRANSCRIPT = """[00:00:01] Good morning everyone, and welcome to today's biology lecture on photosynthesis.
[00:00:08] [Music]
[00:00:12] Photosynthesis is the process by which green plants use sunlight, water and carbon dioxide to make glucose and oxygen.
[00:00:25] It happens mainly in the leaves, inside small organelles called chloroplasts.
[00:00:40] Chlorophyll is the green pigment inside chloroplasts that absorbs light energy.
[00:00:52] Chlorophyll absorbs mostly red and blue light and reflects green light, which is why leaves look green.
[00:01:10] The overall equation is: carbon dioxide plus water, using light energy, gives glucose plus oxygen.
[00:01:30] Photosynthesis has two main stages. The first stage is the light-dependent reactions.
[00:01:45] The light-dependent reactions take place in the thylakoid membranes of the chloroplast.
[00:02:00] In these reactions, light energy is used to split water molecules. This splitting of water is called photolysis.
[00:02:20] Photolysis releases oxygen as a by-product, which is the oxygen that we breathe.
[00:02:35] The light-dependent reactions also produce two energy carriers, called ATP and NADPH.
[00:03:00] The second stage is the Calvin cycle, also known as the light-independent reactions.
[00:03:15] The Calvin cycle takes place in the stroma, which is the fluid that surrounds the thylakoids.
[00:03:30] The Calvin cycle uses ATP and NADPH to fix carbon dioxide into glucose.
[00:03:50] Carbon fixation is the process of turning carbon dioxide from the air into organic molecules.
[00:04:05] The enzyme that performs carbon fixation is called RuBisCO, and it is the most abundant protein on Earth.
[00:04:30] For example, a sunflower converts carbon dioxide from the air into sugars that it stores in its seeds.
[00:05:00] Now let's talk about limiting factors. A limiting factor is the condition that is in shortest supply and controls the rate of photosynthesis.
[00:05:20] The three main limiting factors are light intensity, carbon dioxide concentration and temperature.
[00:05:40] When light intensity increases, the rate of photosynthesis increases until another factor becomes limiting.
[00:06:00] Because enzymes control the Calvin cycle, very high temperatures reduce the rate of photosynthesis.
[00:06:20] Remember that photosynthesis and respiration are linked: respiration uses the glucose and oxygen that photosynthesis produces.
[00:06:45] Farmers use this knowledge in greenhouses, where they add extra carbon dioxide and light to grow crops faster.
[00:07:05] That's all for today. Next week we will look at cellular respiration in more detail.
[00:07:12] [Applause]
"""

SOLAR_MD = """# The Solar System

The Solar System is the Sun together with all the objects that orbit it, including eight planets, their moons,
dwarf planets, asteroids and comets. The Sun contains more than 99 percent of the total mass of the Solar System,
and its gravity keeps every planet in orbit.

## The Inner Planets

The inner planets are Mercury, Venus, Earth and Mars. They are also called terrestrial planets because they have
solid, rocky surfaces. Mercury is the smallest planet and the closest to the Sun. Venus is the hottest planet,
because its thick carbon dioxide atmosphere traps heat through a strong greenhouse effect. Earth is the only
planet known to support life, and liquid water covers about seventy percent of its surface. Mars is called the
Red Planet because iron oxide dust gives its surface a reddish colour.

## The Outer Planets

The outer planets are Jupiter, Saturn, Uranus and Neptune. Jupiter and Saturn are gas giants made mostly of
hydrogen and helium. Uranus and Neptune are ice giants that contain large amounts of water, ammonia and methane
ice. Jupiter is the largest planet, and its Great Red Spot is a storm that has lasted for hundreds of years.
Saturn is famous for its bright rings, which are made of ice and rock particles.

## Smaller Bodies

The asteroid belt is a region between Mars and Jupiter that contains millions of rocky objects. A dwarf planet is
a round body that orbits the Sun but has not cleared its orbit of other objects; Pluto is the best-known example.
Comets are icy bodies that develop a glowing tail when they come close to the Sun. For example, Halley's Comet
returns to the inner Solar System about every 76 years.
"""


def make_pdf(path: Path) -> None:
    styles = getSampleStyleSheet()
    story = [Paragraph("Introduction to Machine Learning", styles["Title"]),
             Paragraph("Course notes – Module 1", styles["Italic"]), Spacer(1, 16)]
    for i, (heading, paragraphs) in enumerate(ML_SECTIONS):
        story.append(Paragraph(heading, styles["Heading2"]))
        story += [Paragraph(p, styles["BodyText"]) for p in paragraphs]
        story.append(Spacer(1, 10))
        if i in (1, 3):
            story.append(PageBreak())
    SimpleDocTemplate(str(path), pagesize=A4, title="Introduction to Machine Learning").build(story)


def make_docx(path: Path) -> None:
    doc = Document()
    doc.add_heading("The Water Cycle – Geography Notes", level=0)
    for heading, paragraphs in WATER_SECTIONS:
        doc.add_heading(heading, level=1)
        for p in paragraphs:
            doc.add_paragraph(p)
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Stage", "What happens"
    for stage, what in [("Evaporation", "Liquid water becomes vapour"), ("Condensation", "Vapour forms cloud droplets"),
                        ("Precipitation", "Water falls to the ground"), ("Collection", "Water gathers in oceans and lakes")]:
        row = table.add_row().cells
        row[0].text, row[1].text = stage, what
    doc.save(str(path))


def main() -> None:
    OUT.mkdir(exist_ok=True)
    make_pdf(OUT / "machine_learning_basics.pdf")
    make_docx(OUT / "water_cycle_notes.docx")
    (OUT / "photosynthesis_lecture_transcript.txt").write_text(PHOTOSYNTHESIS_TRANSCRIPT, encoding="utf-8")
    (OUT / "solar_system.md").write_text(SOLAR_MD, encoding="utf-8")
    for p in sorted(OUT.iterdir()):
        print(f"wrote {p.relative_to(OUT.parent)} ({p.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
